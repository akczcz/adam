"""
render_k8s.py – z výstupu rolegen vyrobí Kubernetes manifesty do infra/k8s/rolegen/ (P2-1: role → Git → Flux, harness už konfiguraci nenosí).

  rolegen-build.yaml        ConfigMap `rolegen-build`: <role>.json (ClaudeAgentOptions), srt-<role>.json, roles.json (registr), opa-data.json,
                            apikeys-template.yaml (policies.apiKey.keys[] s rozpočty per role a placeholderem {zakazka} – klíče per zakázka
                            vydává aplikace při založení zakázky, viz tools/harness_p0_o2/gateway_keys.py)
  infra/images/roles/<role>/  Dockerfile, devcontainer.json, etc/platform/{role.json,srt.json,managed-settings.json} – obraz role (P2-2)
  agentgateway-config.yaml  ConfigMap `agentgateway-config` = base config (infra/k8s/base/agentgateway) + upstream z env $LLM_UPSTREAM_URL
                            + prázdná apiKey policy (mode optional) + egress rolí (P2-4: CONNECT bind, listenery, routy z build/agentgateway/egress.yaml) – component ho aplikuje jako patch base ConfigMapy (overlaye: components: [../../rolegen])

Spuštění: python tools/rolegen/render_k8s.py [--check]   (--check: nic nezapisuje, exit 1 když se vygenerované soubory liší od Gitu – CI gate)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "infra/k8s/rolegen"
IMG = ROOT / "infra/images/roles"   # P2-2: Dockerfile + devcontainer.json + etc/platform per role (az acr build v images.yml)
HEADER = "# GENEROVÁNO: python tools/rolegen/render_k8s.py z knowledge/organization/roles/*.yaml – neupravovat ručně (CI kontroluje `--check`).\n"
LIVE_MODELS = ["claude-haiku-4-5", "claude-sonnet-4-5"]   # P4-2: aliasy live-<model> v gateway (ostrý upstream); P0_MODEL zakázky musí být z tohoto seznamu
DEPLOY_WORKFLOW = "deploy-zakazka.yml"                    # P4-12b: jediný workflow, který smí aplikace spustit (== P0_DEPLOY_WORKFLOW, infra/k8s/base/zakazka)
GITHUB_REPO = "akczcz/adam"                                # P4-2: repozitář platformy (== P0_GITHUB_REPO aplikace, infra/k8s/base/zakazka) – vždy v autorizaci routy github-api; P4-12a: k němu sjednocení `github_repo` tenantů z tenants.yaml


def github_repos(tenants):
    """P4-12a: repozitáře, kam smí routa github-api = repo platformy + `github_repo` tenantů (tenants.yaml), bez duplicit, v pořadí."""
    out = [GITHUB_REPO]
    for t in tenants or []:
        r = t.get("github_repo")
        if r and r not in out: out.append(r)
    return out


def github_egress(cfg, repos=(GITHUB_REPO,)):
    """P4-2: GitHub API pro ostrý běh jen přes gateway – listener github.platform.internal (HTTPS, cert platformy) → routa /api/* → api.github.com
    s TLS k backendu; PAT vkládá gateway (backendAuth ze Secretu agentgateway-github-token, watched), aplikace žádný token nemá. Autorizace v gateway
    = PEP: jen cesty povolených repozitářů (P4-12a: repo platformy + repozitáře tenantů) a metody, které publikace a nasazení potřebují (issue,
    blob/tree/commit/ref, PR, merge; P4-12b workflow_dispatch a čtení běhů Actions v repu platformy). Pody rolí ji nepotřebují
    (PR vzniká z artefaktů přes data API aplikace), proto není v egress_allow rolí ani v srt."""
    tls = cfg["gateways"]["secure"]["listeners"][0]["tls"]
    cfg["gateways"]["secure"]["listeners"].insert(-1, {"name": "github", "hostname": "github.platform.internal", "protocol": "HTTPS", "tls": tls})   # před public-egress ('*')
    paths = " || ".join(f'request.path == "/api/repos/{r}" || request.path.startsWith("/api/repos/{r}/") || request.path == "/repos/{r}" || request.path.startsWith("/repos/{r}/")' for r in repos)
    # P4-12b: PAT má actions:write (dispatch workflow) – gateway pustí z Actions API jen dispatch deploy-zakazka.yml a čtení jeho běhů (riziko: spuštění libovolného workflow)
    actions = f'!request.path.contains("/actions/") || request.path.endsWith("/actions/workflows/{DEPLOY_WORKFLOW}/dispatches") || request.path.endsWith("/actions/workflows/{DEPLOY_WORKFLOW}/runs") || (request.path.contains("/actions/runs/") && request.method == "GET")'
    cfg["routes"].append({"name": "github-api", "gateways": "secure/github", "matches": [{"path": {"pathPrefix": "/api"}}],
                          "policies": {"authorization": {"rules": [{"allow": f'({paths}) && (request.method == "GET" || request.method == "POST" || request.method == "PATCH" || request.method == "PUT") && ({actions})'}]},   # repozitář sám (preflight GET /repos/<repo>) i cesty pod ním; cesta před i po přepisu prefixu (L1b běh 1: GET /repos/<repo> bez lomítka na konci odmítnut 403)
                                       "urlRewrite": {"path": {"prefix": "/"}, "authority": {"full": "api.github.com"}},
                                       "backendAuth": {"key": {"value": {"file": "/etc/platform-egress/github/token"}, "location": {"header": {"name": "Authorization", "prefix": "Bearer "}}}},
                                       "requestHeaderModifier": {"set": {"user-agent": "adam-platform-agentgateway"}}},
                          "backends": [{"host": "$GITHUB_API_BACKEND_HOST", "policies": {"backendTLS": {"hostname": "api.github.com"}}}]})


def render(tenant="acme"):
    with tempfile.TemporaryDirectory() as td:
        r = subprocess.run([sys.executable, str(HERE / "rolegen.py"), "--roles", str(ROOT / "knowledge/organization/roles"), "--out", td, "--tenant", tenant, "--zakazka", "{zakazka}"], capture_output=True, text=True)
        if r.returncode != 0: raise SystemExit(f"rolegen selhal:\n{r.stderr}")
        b = Path(td)
        data = {}
        for f in sorted((b / "agent_sdk").glob("*.json")): data[f.name] = f.read_text()
        for f in sorted((b / "srt").glob("*.json")): data[f"srt-{f.name}"] = f.read_text()
        for f in sorted((b / "k8s").glob("*-pod.yaml")): data[f"pod-{f.name.replace('-pod.yaml', '')}.yaml"] = f.read_text()   # P2-2: šablona podu role pro role_pod.py
        data["roles.json"] = (b / "registry/roles.json").read_text()
        data["tenants.json"] = (b / "registry/tenants.json").read_text()   # P3-2: tenanti (namespace, strop, profil) pro aplikaci (role_pod ns, org.tenants, AG-UI)
        data["spire-entries.json"] = (b / "spire/entries.json").read_text()   # P2-3: registrace SPIRE per role × tenant (aplikuje harness/operátor)
        data["keycloak-clients.json"] = (b / "keycloak/clients.json").read_text()   # P3-6 E2: klienti agent-<role>-<tenant> (federated-jwt, token exchange) + audience mappery platform-gui
        tenants_yaml = (b / "k8s/tenants.yaml").read_text()   # P3-2: Namespace/NetworkPolicy/SA/RBAC/ConfigMap per tenant → infra/k8s/roles (vlastní Flux kustomization)
        tenants = json.loads(data["tenants.json"])
        # P3-2: lidé tenantů musí být v realmu (tools/harness_p0_o2/configs/realm-p0.json – zdroj; kopie v infra/k8s/base/keycloak) se stejným tenant_id
        realm = json.loads((ROOT / "tools/harness_p0_o2/configs/realm-p0.json").read_text()); users = {u["username"]: u for u in realm["users"]}
        for t in tenants:
            for h in t.get("humans", []):
                u = users.get(h)
                if not u or (u.get("attributes") or {}).get("tenant_id") != [t["id"]]: raise SystemExit(f"tenants.yaml: uživatel {h} tenanta {t['id']} chybí v realm-p0.json nebo má jiné tenant_id")
        if (ROOT / "infra/k8s/base/keycloak/realm-p0.json").read_text() != (ROOT / "tools/harness_p0_o2/configs/realm-p0.json").read_text(): raise SystemExit("infra/k8s/base/keycloak/realm-p0.json není kopie tools/harness_p0_o2/configs/realm-p0.json")
        es = ROOT / "tools/role_evals/results/eval-status.json"   # P2-5: eval gate per role (evals.py) – aplikace roli bez prošlého gate nespustí
        if es.exists(): data["eval-status.json"] = es.read_text()
        images = {}
        for d in sorted((b / "images").iterdir()):
            for f in sorted(d.rglob("*")):
                if f.is_file(): images[f"{d.name}/{f.relative_to(d)}"] = f.read_text()
        data["opa-data.json"] = (b / "opa/data.json").read_text()
        tpl = yaml.safe_load((b / f"agentgateway/apikeys-{tenant}-{{zakazka}}.yaml").read_text())
        tpl["policies"]["apiKey"]["mode"] = "optional"   # bez klíče projde request bez role (harnessy G1); klíče rolí jsou strict per budget
        eg = yaml.safe_load((b / "agentgateway/egress.yaml").read_text())   # P2-4: CONNECT bind 3128, HTTPS listenery a routy egressu z rolí (certy a token = Secrety mimo Git)
        data["apikeys-template.yaml"] = yaml.safe_dump(tpl, sort_keys=False, allow_unicode=True)
    # Flux postBuild.substitute by nedefinované ${VAR} v datech (env rolí, např. ${SVID_JWT}) nahradil prázdným řetězcem (P21a 2026-10-25) → vypnout
    build_cm = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "rolegen-build", "annotations": {"kustomize.toolkit.fluxcd.io/substitute": "disabled"}}, "data": data}
    base_cm = next(d for d in yaml.safe_load_all((ROOT / "infra/k8s/base/agentgateway/agentgateway.yaml").read_text()) if d and d.get("kind") == "ConfigMap" and d["metadata"]["name"] == "agentgateway-config")
    cfg = yaml.safe_load(base_cm["data"]["config.yaml"])
    mock = {**cfg["llm"]["models"][0]["params"], "baseUrl": "$LLM_UPSTREAM_URL"}   # env gateway (Deployment): aks mock-upstream v clusteru
    # P4-2: ostrý běh zakázky = alias modelu live-<model> → vždy živé API ($LLM_LIVE_URL, klíč $ANTHROPIC_API_KEY z Key Vaultu). Alias vybírá pod role
    # podle flagu zakázky (P0_MODEL), klíče, rozpočty a ledger gateway platí pro oba stejně.
    # P4-3: žádný catch-all '*' – měřicí upstream dostanou jen explicitní aliasy <model>; neznámý alias (překlep, dvojí prefix live-live-…) gateway
    # odmítne 404 model_not_found (agentgateway 1.6 model_router.rs: shoda přesná / '*' / prefix / suffix). Běh 7 P4-2: catch-all poslal zakázku
    # „ostrý běh“ tiše na mock – v ostrém prostředí nepřípustné.
    cfg["llm"]["models"] = [{"name": f"live-{m}", "provider": "anthropic", "params": {"model": m, "apiKey": "$ANTHROPIC_API_KEY", "baseUrl": "$LLM_LIVE_URL"}} for m in LIVE_MODELS] \
                         + [{"name": m, "provider": "anthropic", "params": {**mock, "model": m}} for m in LIVE_MODELS]
    cfg["llm"]["policies"] = {"apiKey": {"mode": "optional", "location": tpl["policies"]["apiKey"]["location"], "keys": []}}   # klíče doplní aplikace per zakázka
    cfg |= eg
    github_egress(cfg, github_repos(tenants))   # P4-12a: repo platformy + repozitáře tenantů
    gw_cm = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "agentgateway-config"}, "data": {"config.yaml": yaml.safe_dump(cfg, sort_keys=False)}}
    # P3-2: SPIRE server smí atestovat sidecar agenta jen z SA role-<role> v namespacech tenantů (P3-6 E2: SA per role) (k8s_psat service_account_allow_list v base spire.yaml – řádek s markerem)
    spire_path = ROOT / "infra/k8s/base/spire/spire.yaml"; spire_src = spire_path.read_text()
    role_ids = sorted(k.removeprefix("pod-").removesuffix(".yaml") for k in data if k.startswith("pod-"))   # role s podem (šablona pod-<role>.yaml)
    allow = ["platform-data:spire-agent"] + [f"{t['namespace']}:role-{r}" for t in tenants if t.get("namespace") for r in role_ids]   # P3-6 E2: SA per role
    spire_new = re.sub(r'service_account_allow_list = \[[^\n]*', 'service_account_allow_list = [' + ", ".join(f'"{x}"' for x in allow) + ']   # GENEROVÁNO rolegen (tenants.yaml): sidecar spire-agent podu role jen z SA role v ns tenantů (P2-3 Kata: hostPath socket do VM nevede)', spire_src, count=1)
    files_abs = {spire_path: spire_new, ROOT / "infra/k8s/roles/tenants-generated.yaml": HEADER + tenants_yaml}
    return images, files_abs, {"rolegen-build.yaml": HEADER + yaml.safe_dump(build_cm, sort_keys=False, allow_unicode=True),
            "agentgateway-config.yaml": HEADER + yaml.safe_dump(gw_cm, sort_keys=False),
            # Component (ne Kustomization): patch base ConfigMapy gateway smí ležet jen pod adresářem kustomizace, component ho může nést sám
            "kustomization.yaml": HEADER + yaml.safe_dump({"apiVersion": "kustomize.config.k8s.io/v1alpha1", "kind": "Component", "resources": ["rolegen-build.yaml"], "patches": [{"path": "agentgateway-config.yaml"}]}, sort_keys=False)}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--check", action="store_true"); ap.add_argument("--tenant", default="{tenant}", help="placeholder: klíče k-{tenant}-{zakazka}-<role> a labely podu doplní aplikace per zakázka (P3-2)"); a = ap.parse_args()
    images, files_abs, files = render(a.tenant)
    OUT.mkdir(parents=True, exist_ok=True); IMG.mkdir(parents=True, exist_ok=True)
    targets = {OUT / n: c for n, c in files.items()} | {IMG / n: c for n, c in images.items()} | files_abs
    extra = [str(f.relative_to(ROOT)) for f in IMG.rglob("*") if f.is_file() and f not in targets]   # soubory obrazů, které už rolegen negeneruje
    stale = [str(f.relative_to(ROOT)) for f, c in targets.items() if not f.exists() or f.read_text() != c] + extra
    if a.check:
        if stale: print(json.dumps({"stale": stale, "hint": "python tools/rolegen/render_k8s.py && git add infra/k8s/rolegen infra/images/roles"})); sys.exit(1)
        print(json.dumps({"ok": True, "files": len(targets)})); return
    for f in extra: Path(ROOT / f).unlink()
    for f, c in targets.items(): f.parent.mkdir(parents=True, exist_ok=True); f.write_text(c)
    print(json.dumps({"written": len(targets), "changed": stale}))


if __name__ == "__main__":
    main()
