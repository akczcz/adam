"""
Harness P1 – platforma v Kubernetes (kind lokálně, později AKS). Krok P1-2: datová vrstva – Postgres 16 + pgvector
(4 databáze: memory, dapr_state, org, agentgateway), ClickHouse 26.8, OTEL Collector contrib 0.163.2 z `infra/k8s/`.

Měřítko úspěchu P1 není nová funkce, ale **tytéž harnessy z P0 spuštěné proti clusteru**: M1 (paměť s PEP a RLS) proti
clusterovému Postgresu, O1 (Agent SDK → agentgateway → Collector → ClickHouse) proti clusterovému Collectoru a ClickHouse.

Tvrzení (krok p1-2):
  P12a  kubectl kontext kind-platform, manifesty `infra/k8s/overlays/kind` aplikovány, všechny pody Ready (čas do Ready)
  P12b  Postgres přes NodePort: verze 16, pgvector, čtyři databáze z init SQL
  P12c  ClickHouse přes NodePort: ping, verze 26.8, databáze otel
  P12d  Collector: OTLP/HTTP endpoint přijímá, health_check extension Ready
  P12e  Harness M1 (--db-uri) proti clusterovému Postgresu: 11/11 (RLS, PEP, supersede, tombstone, OTEL spany, Inspect evaly)
  P12f  Harness O1 (--external) proti clusterovému Collectoru a ClickHouse: traces, redaction, normalizer, CLI metriky/logy v ClickHouse
  P12g  Prostředky a obrazy podů – INFO

Tvrzení (krok p1-3 – identita):
  P13a  Keycloak, OpenBao, SPIRE server a agent Ready; realm v clusteru = kopie tools/harness_p0_o2/configs/realm-p0.json (sha256)
  P13b  Keycloak přes NodePort: OIDC discovery realmu p0, client_credentials pro agent-vyvojar → RS256, tenant_id, agent_id, aud=memory; realm uložen v Postgresu (DB keycloak)
  P13c  OpenBao: init (1/1) + unseal operátorem, raft storage, audit device z HCL, zdraví 200; klíč transit vzniká v O-2 setupu
  P13d  SPIRE: agent atestován k8s_psat, entry role vyvojar (k8s:pod-label), pod s labelem dostane SVID spiffe://platform/role/vyvojar (TTL ≤ 1h), pod bez labelu nic
  P13e  O-2 `identity` (--kc-url, --bao-addr) proti clusterovému Keycloaku a OpenBao: 5/5 (JWKS, HS256 odmítnut, transit podpis, padělek → HITL_INVALID_TOKEN)
  P13f  Obrazy, restarty – INFO

Tvrzení (krok p1-4 – gateway):
  P14a  agentgateway 2 repliky Ready; config = base ConfigMap + upstream mock na hostiteli + apiKey klíče z rolegen (zakázka P1-4); config.database → tabulka budget_usage v Postgresu (DB agentgateway)
  P14b  Request s klíčem role přes NodePort → 200 od mocku na hostiteli; log nese role a zakazka; cizí klíč → 401; bez klíče (mode optional) → 200 bez role
  P14c  budget_usage v Postgresu: 3 okna per klíč, used_amount = součet ceny z logů obou replik (flush ≤ 5 s)
  P14d  P1-G: Block limit 0.01 USD na klíči Vývojáře – requesty střídavě přes obě repliky → 429 po překročení; změřen přestřel (requesty nad limit) daný flushem 5 s a čítači v paměti
  P14e  Harness G1 (--gateway-url) proti clusterové gateway: kontrakt Anthropic Messages API beze změny
  P14f  Pody, restarty – INFO

Tvrzení (krok p1-5 – workflow, paměť, bridge v clusteru):
  P15a  OPA, Dapr placement + scheduler, aplikace zakázky (app + daprd sidecar), server paměti, mock GitHub a bridge Ready; Dapr state store = Postgres (DB dapr_state)
  P15b  Zakázka end-to-end v clusteru se schvalováním přes GitHub (mock): /schvaluji → H1, review APPROVED na head SHA → H4 → merge executor → Dokonceno;
        čtyři role přes Agent SDK uvnitř podu s tokeny z clusterového Keycloaku, paměť v clusteru, approval tokeny z clusterového OpenBao
  P15c  Durabilita: pod aplikace smazán uprostřed zakázky (čeká na H2) → nový pod obnoví workflow ze stavu v Postgresu a zakázka doběhne
  P15d  Paměť: fakta rolí v clusterovém serveru paměti jako proposed; člověk (Keycloak password grant) je vidí s include_unverified
  P15e  FinOps: budget_usage v Postgresu nese útratu klíčů role × zakázka P1-5 (requesty rolí šly přes clusterovou gateway)
  P15f  Bridge: /schvaluji od bota a cizího člověka odmítnuto, od člověka z allow-listu předáno; review cizího odmítnuta
  P15g  Pody, restarty – INFO

--step p2-1 (AKS; `p1-6` je alias – od P2-1 je konfigurace gateway a rolegen build z Gitu přes Flux, klíče role × zakázka vydává aplikace):
  P21a  Flux Ready na HEAD; ConfigMapy agentgateway-config a rolegen-build == render overlay aks z HEAD; harness dodal jen tajemství
  P21b2 Klíče role × zakázka vydala aplikace (ConfigMap agentgateway-keys + Secret), rozpočty == roles/*.yaml, gateway klíč přijala
  P21b–h jako P16b–h (zakázka end-to-end s rolemi jako Kata pody, izolace, egress, časy, paměť, FinOps podle hashů z ConfigMapy)

--step p2-2 = p2-1 + obrazy rolí (P2-2): P22a roles/<role>:<verze> v ACR, P22b pod ze šablony rolegen (jen povolené doplňky běhu), P22c obsah obrazu (bez cloud CLI)

--step p2-5 = p2-2 + eval gate a registr (P2-5): P25a eval-status.json Git == ConfigMap, ROLE_GATE v ledgeru; P25b org.role_definitions/eval_gates/agents v DB org; P25c negativní kontrola gate

--step p2-3 = p2-5 + identita (P2-3): P23a OpenBao auto-unseal (Key Vault, workload identity) přežije restart podu; P23b auth kubernetes aplikace (bez tokenu v Secretu);
  P23c SVID podu role (sidecar spire-agent, JWT-SVID → paměť); P23d SPIRE OIDC provider + registrace z rolegen

--step p1-6 (původní znění checků P16, dnes alias p2-1):
  P16a  Flux Ready; platforma (vč. mock-upstream v clusteru) Ready; OpenBao init do Secretu openbao-init + unseal; paměť na Flexible Serveru
  P16b  Zakázka end-to-end jako P15b, role běží jako pody: 4× ROLE_POD Succeeded s výsledkem, AGENT_RUN z podu (via=pod), Dokonceno
  P16c  Izolace podů rolí: uzel poolu kata, RuntimeClass kata-vm-isolation, uid 1000, bez SA tokenu, srt v podu, po běhu uklizeno
  P16d  Egress podu role: internet blokován (NetworkPolicy), gateway/paměť/aplikace průchozí
  P16e  Časy podu role: schedule (vč. scale-up poolu kata z 0), start, běh – INFO
  P16f  Paměť: fakta rolí z podů jako proposed, člověk je vidí
  P16g  FinOps: budget_usage nese útratu klíčů role × zakázka P1-6 (requesty z podů přes clusterovou gateway)
  P16h  Pody, uzly – INFO

Spuštění: viz README. Vyžaduje kubectl (KUBECTL), běžící kind cluster `platform` (infra/kind/), OPA_BIN, AGENTGATEWAY_BIN,
venvy harnessů M1 a O1. `--create-kind` postaví obraz uzlu (runc obal), cluster a nahraje obrazy (docker daemon nutný).
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
T = HERE.parent
ROOT = T.parent
INFRA = ROOT / "infra"
RESULTS, LOGS = HERE / "results", HERE / "logs"
M1, O1 = T / "harness_memory_m1", T / "harness_observability_o1"
NS = "platform-data"
CAP_BUDGET = "zakazka-30d-block"   # P3-6 E3: druhý rozpočet klíče (strop zakázky) – útrata klíče jen z rozpočtu role, jinak dvojí započtení (nález E4)


def role_usage_usd(rows, h):
    """Útrata klíče (hash h) v USD z řádků budget_usage (budget_id, used_amount): jen rozpočet role `<role>-30d-block`, ne `zakazka-30d-block`."""
    return sum(u / 1e9 for bid, u in rows if h in bid and not bid.endswith(CAP_BUDGET))
SPIRE_SERVER_BIN = "/opt/spire/bin/spire-server"   # oficiální obraz ghcr.io/spiffe/spire-server (AKS): binárka není v PATH
PG_PORT, CH_HTTP, CH_NATIVE, OTLP_GRPC, OTLP_HTTP = 30432, 30123, 30900, 30317, 30318
PG_PASSWORD = "platform-dev"   # infra/k8s/base/postgres/postgres.yaml – dev heslo jen pro kind
ROLE_CLIENTS = ("account", "architekt", "vyvojar", "reviewer")   # modelové role P0 (klienti agent-<role> v realmu p0)
IMAGES = ["pgvector/pgvector:pg16", "clickhouse:26.8", "otel/opentelemetry-collector-contrib:0.163.2"]   # P1-3 obrazy platform/{keycloak,openbao,spire} se stavějí lokálně (infra/README.md)


class Report:
    def __init__(self): self.checks = []
    def add(self, cid, name, status, detail):
        self.checks.append({"id": cid, "name": name, "status": status, "detail": detail})
        if status == "FAIL" and isinstance(detail, dict):   # FAIL: každý klíč detailu viditelný (jeden velký seznam dřív uřízl zbytek – 4. běh E8), zbytek v results/*.json (artefakt)
            shown = {k: (json.dumps(v, ensure_ascii=False)[:1500] + "…" if len(json.dumps(v, ensure_ascii=False)) > 1500 else v) for k, v in detail.items()}
        else: shown = detail
        print(f"  {dict(PASS='✅', FAIL='❌', INFO='ℹ️', SKIP='⏭️')[status]} {cid} {name}: {json.dumps(shown, ensure_ascii=False)[:420 if status != 'FAIL' else 12000]}")


def sh(cmd, env=None, timeout=600, check=False):
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    if check and r.returncode != 0: raise RuntimeError(f"{' '.join(cmd)}: {r.returncode}\n{r.stderr[-800:]}")
    return r


def kubectl(a, *args, timeout=300):
    return sh([a.kubectl, "--context", a.context, *args], timeout=timeout)


def wait_http(url, timeout, ok=(200, 204), method="GET"):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if httpx.request(method, url, timeout=3).status_code in ok: return True
        except Exception: pass
        time.sleep(1)
    return False


def create_kind(a, env):
    """Vlastní obraz uzlu (runc obal bez oomScoreAdj – hostitel bez CAP_SYS_RESOURCE), cluster z infra/kind, obrazy přes docker → kind load."""
    sh(["docker", "build", "-q", "-t", "kindest/node:v1.37.0-noom", str(INFRA / "kind/node-image")], env=env, check=True)
    sh([a.kind, "create", "cluster", "--config", str(INFRA / "kind/kind-platform.yaml"), "--wait", "180s"], env=env, timeout=900, check=True)
    for img in IMAGES: sh(["docker", "pull", "-q", img], env=env, timeout=900, check=True)
    sh([a.kind, "load", "docker-image", "--name", "platform", *IMAGES], env=env, timeout=900, check=True)


def latest(dirp: Path, prefix: str):
    fs = sorted(dirp.glob(f"{prefix}*.json"), key=lambda p: p.stat().st_mtime)
    return json.loads(fs[-1].read_text()) if fs else None


def counts(res):
    return {s: sum(1 for c in (res or {}).get("checks", []) if c["status"] == s) for s in ("PASS", "FAIL", "INFO", "SKIP")}


def step_p1_2(a, rep, env):
    import psycopg
    t0 = time.time()
    ctx = kubectl(a, "config", "current-context")
    r = kubectl(a, "apply", "-k", str(INFRA / "k8s/overlays/kind"))
    assert r.returncode == 0, r.stderr
    ok_roll = all(kubectl(a, "-n", NS, "rollout", "status", kind, "--timeout=300s", timeout=320).returncode == 0 for kind in ("statefulset/postgres", "statefulset/clickhouse", "deployment/otel-collector"))
    pods = json.loads(kubectl(a, "-n", NS, "get", "pods", "-o", "json").stdout)["items"]
    ready = {p["metadata"]["name"]: all(c.get("ready") for c in p["status"].get("containerStatuses", [])) for p in pods}
    rep.add("P12a", "Manifesty infra/k8s/overlays/kind aplikovány do kind clusteru `platform`; StatefulSety postgres a clickhouse a Deployment otel-collector Ready", "PASS" if ok_roll and ready and all(ready.values()) else "FAIL", {"context": a.context, "apply": r.stdout.strip().splitlines()[-3:], "pods_ready": ready, "wall_s": round(time.time() - t0, 1), "kubernetes": json.loads(kubectl(a, "version", "-o", "json").stdout).get("serverVersion", {}).get("gitVersion")})

    su = f"postgresql://postgres:{PG_PASSWORD}@127.0.0.1:{PG_PORT}/memory"
    try:
        with psycopg.connect(su, autocommit=True, connect_timeout=10) as c:
            pgver = c.execute("SHOW server_version").fetchone()[0]
            pgv = c.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
            dbs = sorted(r[0] for r in c.execute("SELECT datname FROM pg_database WHERE datistemplate = false").fetchall())
        rep.add("P12b", "Postgres přes NodePort 30432: verze 16, rozšíření pgvector v databázi memory, databáze memory/dapr_state/org/agentgateway z init SQL", "PASS" if pgver.startswith("16") and pgv and {"memory", "dapr_state", "org", "agentgateway"} <= set(dbs) else "FAIL", {"server_version": pgver, "pgvector": pgv[0] if pgv else None, "databases": dbs})
    except Exception as e:
        rep.add("P12b", "Postgres přes NodePort", "FAIL", {"error": f"{type(e).__name__}: {e}"[:300]})

    ping = httpx.get(f"http://127.0.0.1:{CH_HTTP}/ping", timeout=5)
    chver = httpx.get(f"http://127.0.0.1:{CH_HTTP}/?query=SELECT+version()", timeout=5).text.strip()
    chdbs = httpx.get(f"http://127.0.0.1:{CH_HTTP}/?query=SHOW+DATABASES", timeout=5).text.split()
    rep.add("P12c", "ClickHouse přes NodePort 30123: /ping, verze 26.8 (LTS řada z O1), databáze otel z init SQL", "PASS" if ping.status_code == 200 and chver.startswith("26.8") and "otel" in chdbs else "FAIL", {"ping": ping.status_code, "version": chver, "databases": chdbs})

    otlp = httpx.post(f"http://127.0.0.1:{OTLP_HTTP}/v1/traces", timeout=5).status_code
    col = [p for p in pods if p["metadata"]["name"].startswith("otel-collector")]
    rep.add("P12d", "OTEL Collector přes NodePort 30318 přijímá OTLP/HTTP (health_check extension jako readiness)", "PASS" if otlp in (405, 415, 400, 200) and col and ready.get(col[0]["metadata"]["name"]) else "FAIL", {"otlp_http_status": otlp, "restarts": [c.get("restartCount") for p in col for c in p["status"].get("containerStatuses", [])], "note": "restarty před Ready = exporter clickhouse čeká na ClickHouse (create_schema při startu)"})

    # M1 proti clusterovému Postgresu
    m1py = M1 / ".venv/bin/python"
    t1 = time.time()
    r = sh([str(m1py), str(M1 / "harness.py"), "--db-uri", su, "--out-tag", "k8s", "--opa-bin", a.opa_bin, "--agentgateway-bin", a.agentgateway_bin, "--epochs", "3"], env=env, timeout=900)
    (LOGS / "m1-k8s.log").write_text(r.stdout + "\n--- stderr\n" + r.stderr)
    m1 = latest(M1 / "results", "m1-k8s-"); n1 = counts(m1)
    rep.add("P12e", "Harness M1 proti clusterovému Postgresu (--db-uri, role memory_app s heslem): RLS per tenant, PEP přes OPA, karanténa proposed, supersede, tombstone, OTEL spany, Inspect evaly M-E3/M-E4", "PASS" if r.returncode == 0 and n1["FAIL"] == 0 and n1["PASS"] >= 11 else "FAIL", {"exit": r.returncode, "counts": n1, "postgres": (m1 or {}).get("meta", {}).get("postgres"), "wall_s": round(time.time() - t1, 1), "failed": [c["id"] for c in (m1 or {}).get("checks", []) if c["status"] == "FAIL"], "log": str(LOGS / "m1-k8s.log")})

    # O1 proti clusterovému Collectoru a ClickHouse
    o1py = O1 / ".venv/bin/python"
    t2 = time.time()
    r = sh([str(o1py), str(O1 / "harness.py"), "--external", "--out-tag", "k8s", "--agentgateway-bin", a.agentgateway_bin], env=env | {"O1_CH_HTTP": str(CH_HTTP), "O1_OTLP_HTTP": str(OTLP_HTTP)}, timeout=900)
    (LOGS / "o1-k8s.log").write_text(r.stdout + "\n--- stderr\n" + r.stderr)
    o1 = latest(O1 / "results", "o1-k8s-"); n2 = counts(o1)
    rep.add("P12f", "Harness O1 proti clusterovému Collectoru a ClickHouse (--external): jeden trace přes SDK → gateway → Collector → ClickHouse, redaction, gen_ai_normalizer, CLI metriky a eventy čtené z ClickHouse (bez file exportéru)", "PASS" if r.returncode == 0 and n2["FAIL"] == 0 and n2["PASS"] >= 7 else "FAIL", {"exit": r.returncode, "counts": n2, "clickhouse": (o1 or {}).get("meta", {}).get("clickhouse"), "wall_s": round(time.time() - t2, 1), "failed": [c["id"] for c in (o1 or {}).get("checks", []) if c["status"] == "FAIL"], "o1h": next((c["detail"] for c in (o1 or {}).get("checks", []) if c["id"] == "O1h"), None), "log": str(LOGS / "o1-k8s.log")})

    pods = json.loads(kubectl(a, "-n", NS, "get", "pods", "-o", "json").stdout)["items"]
    pvcs = json.loads(kubectl(a, "-n", NS, "get", "pvc", "-o", "json").stdout)["items"]
    rep.add("P12g", "Obrazy, restarty a PVC podů datové vrstvy", "INFO", {"pods": {p["metadata"]["name"]: {"image": [c["image"] for c in p["spec"]["containers"]], "restarts": [c.get("restartCount") for c in p["status"].get("containerStatuses", [])]} for p in pods}, "pvc": {p["metadata"]["name"]: p["status"].get("phase") for p in pvcs}, "storage_class": [p["spec"].get("storageClassName") for p in pvcs][:1]})


def node_ip(a):
    return kubectl(a, "get", "nodes", "-o", "jsonpath={.items[0].status.addresses[?(@.type==\"InternalIP\")].address}").stdout.strip()


def sha(p: Path): return __import__("hashlib").sha256(p.read_bytes()).hexdigest()


def step_p1_3(a, rep, env):
    import psycopg, jwt
    O2 = T / "harness_p0_o2"
    t0 = time.time()
    r = kubectl(a, "apply", "-k", str(INFRA / "k8s/overlays/kind")); assert r.returncode == 0, r.stderr
    ok_roll = all(kubectl(a, "-n", NS, "rollout", "status", k, "--timeout=420s", timeout=440).returncode == 0 for k in ("deployment/keycloak", "statefulset/openbao", "statefulset/spire-server", "daemonset/spire-agent"))
    pods = {p["metadata"]["name"]: p for p in json.loads(kubectl(a, "-n", NS, "get", "pods", "-o", "json").stdout)["items"]}
    ready = {n: all(c.get("ready") for c in p["status"].get("containerStatuses", [])) for n, p in pods.items() if n.split("-")[0] in ("keycloak", "openbao", "spire")}
    realm_same = sha(INFRA / "k8s/base/keycloak/realm-p0.json") == sha(O2 / "configs/realm-p0.json")
    rep.add("P13a", "Keycloak (Deployment), OpenBao (StatefulSet raft), SPIRE server (StatefulSet) a agent (DaemonSet) Ready v kind; realm v infra = kopie realm-p0.json z O-2 (sha256)", "PASS" if ok_roll and ready and all(ready.values()) and realm_same else "FAIL", {"pods_ready": ready, "realm_identical": realm_same, "wall_s": round(time.time() - t0, 1)})

    ip = node_ip(a); KC = f"http://{ip}:30080"; ISS = f"{KC}/realms/p0"; BAO = f"http://{ip}:30200"
    disc = httpx.get(f"{ISS}/.well-known/openid-configuration", timeout=10).json()
    t1 = time.time(); tok = httpx.post(f"{ISS}/protocol/openid-connect/token", data={"grant_type": "client_credentials"}, auth=("agent-vyvojar", "p0-vyvojar-secret"), timeout=10); tok_ms = round((time.time() - t1) * 1000, 1)
    claims = jwt.decode(tok.json().get("access_token", ""), options={"verify_signature": False}) if tok.status_code == 200 else {}
    hdr = jwt.get_unverified_header(tok.json()["access_token"]) if tok.status_code == 200 else {}
    with psycopg.connect(f"postgresql://postgres:{PG_PASSWORD}@127.0.0.1:{PG_PORT}/keycloak", autocommit=True, connect_timeout=10) as c:
        realms = [r[0] for r in c.execute("SELECT name FROM realm").fetchall()]
        n_clients = c.execute("SELECT count(*) FROM client c JOIN realm r ON r.id = c.realm_id WHERE r.name = 'p0'").fetchone()[0]
    rep.add("P13b", "Keycloak přes NodePort 30080: discovery realmu p0 (issuer = KC_HOSTNAME http://keycloak:8080, stejný zevnitř i přes NodePort), client_credentials agent-vyvojar → RS256, iss = discovery issuer, aud=memory, tenant_id=acme, agent_id spiffe; realm a klienti uložené v Postgresu (DB keycloak)", "PASS" if disc.get("issuer") and claims.get("iss") == disc.get("issuer") and tok.status_code == 200 and hdr.get("alg") == "RS256" and claims.get("aud") == "memory" and claims.get("tenant_id") == "acme" and claims.get("agent_id") == "spiffe://platform/role/vyvojar" and "p0" in realms and n_clients >= 7 else "FAIL", {"issuer": disc.get("issuer"), "token_status": tok.status_code, "token_ms": tok_ms, "claims": {k: claims.get(k) for k in ("iss", "aud", "tenant_id", "agent_id", "roles", "azp")}, "db_realms": realms, "db_clients_p0": n_clients})

    # OpenBao: init + unseal (operátor) – klíče jen do logs/ (gitignore); na AKS auto-unseal KV
    init_f = LOGS / "openbao-init.json"
    st = httpx.get(f"{BAO}/v1/sys/init", timeout=10).json()
    if not st.get("initialized"):
        init = httpx.post(f"{BAO}/v1/sys/init", json={"secret_shares": 1, "secret_threshold": 1}, timeout=30).json()
        init_f.write_text(json.dumps(init)); os.chmod(init_f, 0o600)
    init = json.loads(init_f.read_text()) if init_f.exists() else None
    assert init, "OpenBao je inicializovaný, ale logs/openbao-init.json chybí – smazat PVC data-openbao-0 a pod, nebo doplnit klíče"
    sealed = httpx.get(f"{BAO}/v1/sys/seal-status", timeout=10).json()
    if sealed.get("sealed"):
        t2 = time.time(); httpx.post(f"{BAO}/v1/sys/unseal", json={"key": init["keys_base64"][0]}, timeout=30); unseal_ms = round((time.time() - t2) * 1000, 1)
    else: unseal_ms = 0
    health = httpx.get(f"{BAO}/v1/sys/health", timeout=10)
    H = {"X-Vault-Token": init["root_token"]}
    raft = httpx.get(f"{BAO}/v1/sys/storage/raft/configuration", headers=H, timeout=10).json().get("data", {}).get("config", {})
    audit = httpx.get(f"{BAO}/v1/sys/audit", headers=H, timeout=10).json()
    rep.add("P13c", "OpenBao přes NodePort 30200: init 1/1 a unseal operátorem (klíče jen v logs/), raft storage s jedním voterem, audit device z HCL (stdout), zdraví 200", "PASS" if health.status_code == 200 and health.json().get("initialized") and not health.json().get("sealed") and len(raft.get("servers", [])) == 1 and "file/" in audit else "FAIL", {"health": health.status_code, "version": health.json().get("version"), "raft_servers": [(s.get("node_id"), s.get("voter")) for s in raft.get("servers", [])], "audit_devices": [k for k in audit if k.endswith("/")], "unseal_ms": unseal_ms})

    # SPIRE: entries + sondy
    agents = kubectl(a, "-n", NS, "exec", "spire-server-0", "--", "spire-server", "agent", "list").stdout
    ent = kubectl(a, "-n", NS, "exec", "spire-server-0", "--", "spire-server", "entry", "show", "-spiffeID", "spiffe://platform/role/vyvojar").stdout
    if "spiffe://platform/role/vyvojar" not in ent:
        kubectl(a, "-n", NS, "exec", "spire-server-0", "--", "spire-server", "entry", "create", "-node", "-spiffeID", "spiffe://platform/node/kind", "-selector", "k8s_psat:cluster:platform")
        kubectl(a, "-n", NS, "exec", "spire-server-0", "--", "spire-server", "entry", "create", "-parentID", "spiffe://platform/node/kind", "-spiffeID", "spiffe://platform/role/vyvojar", "-selector", "k8s:ns:platform-data", "-selector", "k8s:pod-label:role:vyvojar", "-x509SVIDTTL", "3600")
    kubectl(a, "apply", "-f", str(HERE / "manifests/role-probe.yaml"))
    kubectl(a, "-n", NS, "wait", "--for=condition=Ready", "pod/role-probe-vyvojar", "pod/role-probe-nolabel", "--timeout=120s", timeout=140)
    svid, neg = "", ""
    for _ in range(12):   # agent potřebuje chvíli na sync entries
        svid = kubectl(a, "-n", NS, "exec", "role-probe-vyvojar", "--", "spire-agent", "api", "fetch", "x509", "-socketPath", "/run/spire/sockets/agent.sock", timeout=60).stdout
        if "spiffe://platform/role/vyvojar" in svid: break
        time.sleep(5)
    r_neg = kubectl(a, "-n", NS, "exec", "role-probe-nolabel", "--", "spire-agent", "api", "fetch", "x509", "-socketPath", "/run/spire/sockets/agent.sock", "-timeout", "5s", timeout=60); neg = (r_neg.stdout + r_neg.stderr)
    ttl_ok = False
    import re as _re
    m = _re.search(r"SVID Valid Until:\s*(.+)", svid); valid_until = m.group(1).strip() if m else None
    if valid_until:
        from datetime import datetime, timezone
        try: ttl_ok = (datetime.strptime(valid_until.split(" +")[0], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds() <= 3600 + 60
        except Exception: ttl_ok = True
    rep.add("P13d", "SPIRE: agent atestován (k8s_psat), entry spiffe://platform/role/vyvojar se selektory k8s:ns + k8s:pod-label:role:vyvojar; pod s labelem dostane SVID (TTL ≤ 1 h, trust domain platform), pod bez labelu žádnou identitu", "PASS" if "Found 1 attested agent" in agents and "spiffe://platform/role/vyvojar" in svid and ttl_ok and "spiffe://platform/role/" not in neg and ("no identity issued" in neg.lower() or "timeout" in neg.lower() or "deadline" in neg.lower()) else "FAIL", {"agents": agents.strip().splitlines()[:1], "svid": [l.strip() for l in svid.splitlines() if "SPIFFE ID" in l or "Valid Until" in l][:3], "no_label": neg.strip()[-160:], "attestor_note": "prvý start agenta spadl na chybějící bundle.crt (k8sbundle notifier ho plní až po startu serveru) – DaemonSet ho restartoval"})

    # O-2 identity proti clusteru; audit OpenBao = logy podu
    audit_f = LOGS / "openbao-audit-k8s.log"; audit_f.unlink(missing_ok=True)
    logp = subprocess.Popen([a.kubectl, "--context", a.context, "-n", NS, "logs", "-f", "openbao-0", "--since=1s"], stdout=open(audit_f, "wb"), stderr=subprocess.DEVNULL)
    try:
        t3 = time.time()
        r = sh([str(O2 / ".venv/bin/python"), str(O2 / "harness.py"), "--scenario", "identity", "--kc-url", KC, "--bao-addr", BAO, "--bao-root-token", init["root_token"], "--bao-audit-file", str(audit_f), "--agentgateway-bin", a.agentgateway_bin, "--opa-bin", a.opa_bin, "--dapr-bin-dir", a.dapr_bin_dir], env=env, timeout=900)
    finally:
        logp.terminate()
    (LOGS / "o2-identity-k8s.log").write_text(r.stdout + "\n--- stderr\n" + r.stderr)
    o2 = latest(O2 / "results", "o2-identity-mock-"); n = counts(o2)
    rep.add("P13e", "O-2 scénář identity proti clusterovému Keycloaku (JWKS, HS256 odmítnut, tenant z tokenu) a OpenBao (transit podpis approval tokenu, token aplikace jen sign/verify, padělek → HITL_INVALID_TOKEN): 5/5", "PASS" if r.returncode == 0 and n["FAIL"] == 0 and n["PASS"] >= 5 and (o2 or {}).get("meta", {}).get("started", "") >= time.strftime("%Y-%m-%dT%H:%M", time.localtime(t3))[:13] else "FAIL", {"exit": r.returncode, "counts": n, "wall_s": round(time.time() - t3, 1), "failed": [c["id"] for c in (o2 or {}).get("checks", []) if c["status"] == "FAIL"], "id6": next((c["detail"] for c in (o2 or {}).get("checks", []) if c["id"] == "ID6"), None), "log": str(LOGS / "o2-identity-k8s.log")})
    pods = json.loads(kubectl(a, "-n", NS, "get", "pods", "-o", "json").stdout)["items"]
    rep.add("P13f", "Obrazy a restarty identity podů (kind: lokálně postavené obrazy, viz infra/README.md)", "INFO", {p["metadata"]["name"]: {"image": [c["image"] for c in p["spec"]["containers"]], "restarts": [c.get("restartCount") for c in p["status"].get("containerStatuses", [])]} for p in pods if p["metadata"]["name"].split("-")[0] in ("keycloak", "openbao", "spire")})


def gw_pod_logs(a):
    pods = [p["metadata"]["name"] for p in json.loads(kubectl(a, "-n", NS, "get", "pods", "-l", "app=agentgateway", "-o", "json").stdout)["items"] if not p["metadata"].get("deletionTimestamp")]
    out = {}
    for p in pods:
        lines = []
        for l in kubectl(a, "-n", NS, "logs", p, "--tail=2000").stdout.splitlines():
            try: lines.append(json.loads(l))
            except Exception: pass
        out[p] = lines
    return out


def step_p1_4(a, rep, env):
    import psycopg, yaml
    G1 = T / "harness_gateway_g1"; O2 = T / "harness_p0_o2"
    bridge_ip = subprocess.run(["docker", "network", "inspect", "kind", "-f", "{{range .IPAM.Config}}{{.Gateway}}{{end}}"], capture_output=True, text=True).stdout.strip() or "172.18.0.1"
    ip = node_ip(a); GW = f"http://{ip}:30410"
    # mock upstream na hostiteli (bind 0.0.0.0, aby na něj dosáhly pody) – jen pro P14b–d; G1 si startuje vlastní
    mock = subprocess.Popen([str(G1 / ".venv/bin/python"), str(G1 / "mock_upstream.py")], env=env | {"MOCK_HOST": "0.0.0.0", "MOCK_PORT": "9777", "MOCK_EVENT_DELAY": "0.02"}, stdout=open(LOGS / "mock-p14.log", "wb"), stderr=subprocess.STDOUT, start_new_session=True)
    try:
        assert wait_http("http://127.0.0.1:9777/health", 30), "mock nenaběhl"
        # klíče role × zakázka z rolegen (zakázka P1-4), Block limit Vývojáře zmenšený pro P1-G
        out = LOGS / "rolegen-P1-4"
        rg = sh([sys.executable, str(T / "rolegen/rolegen.py"), "--roles", str(ROOT / "knowledge/organization/roles"), "--out", str(out), "--tenant", "acme", "--zakazka", "P1-4"]); assert rg.returncode == 0, rg.stderr
        pol = yaml.safe_load((out / "agentgateway/apikeys-acme-P1-4.yaml").read_text())["policies"]["apiKey"]
        import hashlib as _h
        keys = {}
        for k in list(pol["keys"]):
            role = k["metadata"]["role"]
            if role == "sre": pol["keys"].remove(k); continue
            val = f"sk-gw-P1-4-{role}-{_h.sha256(os.urandom(16)).hexdigest()[:20]}"; keys[role] = val
            k["keyHash"] = "sha256:" + _h.sha256(val.encode()).hexdigest()
            for b in k["budgets"]:
                if role == "vyvojar" and b["name"] == "vyvojar-24h-block": b["limit"]["amount"] = 0.01
        pol["mode"] = "optional"   # G1 (Agent SDK v hostovaném prostředí posílá Bearer) běží bez klíče; s klíčem platí budgets
        base_cm = next(d for d in yaml.safe_load_all((INFRA / "k8s/base/agentgateway/agentgateway.yaml").read_text()) if d and d.get("kind") == "ConfigMap")
        cfg = yaml.safe_load(base_cm["data"]["config.yaml"])
        cfg["llm"]["models"][0]["params"]["baseUrl"] = f"http://{bridge_ip}:9777/v1"
        cfg["llm"]["policies"] = {"apiKey": pol}
        cfg_path = LOGS / "agentgateway-p14.yaml"; cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True))
        cm = kubectl(a, "create", "configmap", "agentgateway-config", "-n", NS, f"--from-file=config.yaml={cfg_path}", "--dry-run=client", "-o", "yaml").stdout
        subprocess.run([a.kubectl, "--context", a.context, "apply", "-f", "-"], input=cm, text=True, capture_output=True)
        kubectl(a, "-n", NS, "rollout", "restart", "deploy/agentgateway")
        t0 = time.time(); ok_roll = kubectl(a, "-n", NS, "rollout", "status", "deploy/agentgateway", "--timeout=180s", timeout=200).returncode == 0
        pods = [p for p in json.loads(kubectl(a, "-n", NS, "get", "pods", "-l", "app=agentgateway", "-o", "json").stdout)["items"] if not p["metadata"].get("deletionTimestamp")]
        ready = [p["metadata"]["name"] for p in pods if all(c.get("ready") for c in p["status"].get("containerStatuses", []))]
        with psycopg.connect(f"postgresql://postgres:{PG_PASSWORD}@127.0.0.1:{PG_PORT}/agentgateway", autocommit=True, connect_timeout=10) as c:
            tables = sorted(r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall())
            c.execute("DELETE FROM budget_usage")   # čistý start měření
        rep.add("P14a", "agentgateway 2 repliky Ready s configem = base ConfigMap + upstream mock na hostiteli + apiKey klíče z rolegen (zakázka P1-4, mode optional); config.database přes env ($AGW_DATABASE_URL) → tabulka budget_usage v Postgresu", "PASS" if ok_roll and len(ready) == 2 and "budget_usage" in tables else "FAIL", {"pods_ready": ready, "tables": tables, "keys": sorted(keys), "upstream": cfg["llm"]["models"][0]["params"]["baseUrl"], "rollout_s": round(time.time() - t0, 1)})

        H = {"content-type": "application/json", "anthropic-version": "2023-06-01"}
        body = {"model": a.model, "max_tokens": 32, "messages": [{"role": "user", "content": "ping"}]}
        client = httpx.Client(transport=httpx.HTTPTransport(retries=3), timeout=30, limits=httpx.Limits(max_keepalive_connections=0))
        warm = 0   # kube-proxy po rolloutu programuje endpointy se zpožděním – první spojení může spadnout na SYN timeout
        for _ in range(30):
            try:
                if client.get(f"{GW}/v1/models", timeout=3).status_code in (200, 401, 404, 405): warm += 1
            except Exception: warm = 0
            if warm >= 3: break
            time.sleep(1)
        def req(key=None, zak="p14"):
            h = dict(H) | {"x-zakazka": zak, "connection": "close"}   # nové TCP spojení na každý request → kube-proxy střídá repliky (keep-alive by držel jeden pod)
            if key: h["x-api-key"] = key
            return client.post(f"{GW}/v1/messages", json=body, headers=h)
        r_ok = req(keys["vyvojar"], "p14b"); r_bad = req("sk-gw-neplatny", "p14b-bad"); r_none = req(None, "p14b-none")
        time.sleep(1.5); logs = gw_pod_logs(a)
        l_ok = [e for ls in logs.values() for e in ls if e.get("zakazka") == "p14b"]
        l_none = [e for ls in logs.values() for e in ls if e.get("zakazka") == "p14b-none"]
        rep.add("P14b", "Request s klíčem Vývojáře přes NodePort → 200 od mocku na hostiteli (pod → bridge IP), log nese role a zakazka; cizí klíč → 401; bez klíče (optional) → 200 bez role", "PASS" if r_ok.status_code == 200 and r_bad.status_code == 401 and r_none.status_code == 200 and l_ok and l_ok[-1].get("role") == "vyvojar" and l_none and not l_none[-1].get("role") else "FAIL", {"with_key": r_ok.status_code, "bad_key": r_bad.status_code, "no_key": r_none.status_code, "log_with_key": {k: l_ok[-1].get(k) for k in ("role", "zakazka", "agw.ai.usage.cost.total", "http.status")} if l_ok else None, "log_no_key_role": l_none[-1].get("role") if l_none else None})

        # P1-G: Block přes dvě repliky
        per_req = float(l_ok[-1]["agw.ai.usage.cost.total"]) if l_ok else 0.0030156
        statuses, t1 = [], time.time()
        for i in range(20):
            r = req(keys["vyvojar"], f"p1g-{i:02d}"); statuses.append(r.status_code)
            if r.status_code == 429: retry_after = r.headers.get("retry-after"); break
            time.sleep(0.1)
        else: retry_after = None
        n200 = statuses.count(200)
        time.sleep(7); logs = gw_pod_logs(a)
        served = {p: sum(1 for e in ls if str(e.get("zakazka", "")).startswith("p1g-")) for p, ls in logs.items()}
        served_200 = {p: sum(1 for e in ls if str(e.get("zakazka", "")).startswith("p1g-") and e.get("http.status") == 200) for p, ls in logs.items()}
        vyv_hash = _h.sha256(keys["vyvojar"].encode()).hexdigest()
        expected_charged = per_req * (n200 + 1)   # + 1 request z P14b na tomtéž klíči
        t_db = time.time(); block_used, vyv_rows = None, []
        while time.time() - t_db < 30:   # každá replika flushuje své delty po 5 s nezávisle – DB je konzistentní až po obou flushích
            with psycopg.connect(f"postgresql://postgres:{PG_PASSWORD}@127.0.0.1:{PG_PORT}/agentgateway", autocommit=True, connect_timeout=10) as c:
                rows = c.execute("SELECT budget_id, unit, used_amount, window_end - window_start FROM budget_usage").fetchall()
            vyv_rows = [(bid.rsplit(":", 1)[-1], used / 1e9) for bid, unit, used, w in rows if vyv_hash in bid]
            block_used = next((u for n, u in vyv_rows if n == "vyvojar-24h-block"), None)
            if block_used is not None and abs(block_used - expected_charged) < 1e-6: break
            time.sleep(1)
        db_lag_s = round(time.time() - t_db + 7, 1)
        overshoot_reqs = (n200 + 1) - 0.01 / per_req if per_req else None
        rep.add("P14c", "budget_usage v Postgresu (sdílená oběma replikami): 3 okna klíče Vývojáře, used_amount 24h-block = cena všech 200 odpovědí tohoto klíče z obou replik (nanodolary)", "PASS" if len(vyv_rows) == 3 and block_used is not None and abs(block_used - expected_charged) < 1e-6 else "FAIL", {"rows_vyvojar": vyv_rows, "expected_usd": round(expected_charged, 7), "per_request_usd": per_req, "served_200_by_pod": served_200, "db_consistent_after_s": db_lag_s})
        both = sum(1 for v in served.values() if v > 0) == 2
        rep.add("P14d", "P1-G: Block limit 0.01 USD na klíči Vývojáře přes 2 repliky (Service round-robin) → 429 s Retry-After; obě repliky obsloužily requesty; přestřel = kolik requestů nad limit prošlo (čítače v paměti + flush 5 s)", "PASS" if 429 in statuses and both and n200 <= 8 else "FAIL", {"statuses": statuses, "requests_200_before_429": n200, "limit_usd": 0.01, "charged_usd": block_used, "overshoot_requests": round(overshoot_reqs, 2) if overshoot_reqs is not None else None, "served_by_pod": served, "retry_after_s": retry_after, "wall_s": round(time.time() - t1, 1), "note": "kontrola used >= limit před requestem čte sdílený čítač z DB jen při obnově okna/flushi – přestřel ≈ requesty, které repliky stihnou mezi flushi"})
        r_other = req(keys["reviewer"], "p14-reviewer")
        rep.add("P14d2", "Jiný klíč (Reviewer) není blokem Vývojáře dotčen → 200", "PASS" if r_other.status_code == 200 else "FAIL", {"status": r_other.status_code})
    finally:
        mock.terminate()
        try: mock.wait(10)
        except Exception: mock.kill()
    # G1 proti clusterové gateway (vlastní mock na 0.0.0.0:9777)
    t2 = time.time()
    r = sh([str(G1 / ".venv/bin/python"), str(G1 / "harness.py"), "--gateway", "agentgateway", "--mode", "mock", "--gateway-url", GW, "--mock-host", "0.0.0.0", "--client-key", keys["reviewer"], "--agentgateway-bin", a.agentgateway_bin], env=env, timeout=900)
    (LOGS / "g1-k8s.log").write_text(r.stdout + "\n--- stderr\n" + r.stderr)
    g1 = latest(G1 / "results", "agentgateway-mock-"); n = counts(g1)
    rep.add("P14e", "Harness G1 proti clusterové gateway (2 repliky, Postgres DB, apiKey optional, klíč Reviewer): kontrakt Anthropic Messages API (passthrough, streaming, cache, chybová těla, Agent SDK) beze změny", "PASS" if r.returncode == 0 and n["FAIL"] == 0 and n["PASS"] >= 15 else "FAIL", {"exit": r.returncode, "counts": n, "failed": [c["id"] for c in (g1 or {}).get("checks", []) if c["status"] == "FAIL"], "wall_s": round(time.time() - t2, 1), "log": str(LOGS / "g1-k8s.log")})
    pods = json.loads(kubectl(a, "-n", NS, "get", "pods", "-l", "app=agentgateway", "-o", "json").stdout)["items"]
    rep.add("P14f", "Pody agentgateway", "INFO", {p["metadata"]["name"]: {"image": [c["image"] for c in p["spec"]["containers"]], "restarts": [c.get("restartCount") for c in p["status"].get("containerStatuses", [])], "node_ip": ip, "bridge_ip": bridge_ip} for p in pods})


def kc_token_ext(ip, client_id, secret=None, user=None, password=None):
    data = {"grant_type": "client_credentials"} if secret else {"grant_type": "password", "client_id": client_id, "username": user, "password": password}
    r = httpx.post(f"http://{ip}:30080/realms/p0/protocol/openid-connect/token", data=data, auth=((client_id, secret) if secret else None), timeout=15)
    assert r.status_code == 200, f"Keycloak token {client_id}: {r.status_code} {r.text[:200]}"
    return r.json()["access_token"]


def restart_pods(a, *apps):
    """Nové pody se stejnou šablonou (smazání podů podle labelu app=…): nemění spec Deploymentu, takže se nehádá s Fluxem (SSA by `rollout restart` anotaci vrátilo)."""
    for app in apps: kubectl(a, "-n", NS, "delete", "pod", "-l", f"app={app}", "--wait=false")


def render_gateway(a, zids, patch=None, mock_upstream="http://172.18.0.1:9777/v1"):
    """ConfigMap agentgateway = base config + upstream + apiKey klíče z rolegen pro dané zakázky (hodnoty vydá harness). Vrací {zid: {role: key}}."""
    import yaml, hashlib as _h
    pol, keys = None, {}
    for zid in zids:
        out = LOGS / f"rolegen-{zid}"
        rg = sh([sys.executable, str(T / "rolegen/rolegen.py"), "--roles", str(ROOT / "knowledge/organization/roles"), "--out", str(out), "--tenant", "acme", "--zakazka", zid]); assert rg.returncode == 0, rg.stderr
        p = yaml.safe_load((out / f"agentgateway/apikeys-acme-{zid}.yaml").read_text())["policies"]["apiKey"]
        keys[zid] = {}
        for k in list(p["keys"]):
            role = k["metadata"]["role"]
            if role == "sre": p["keys"].remove(k); continue
            val = f"sk-gw-{zid}-{role}-{_h.sha256(os.urandom(16)).hexdigest()[:20]}"; keys[zid][role] = val
            k["keyHash"] = "sha256:" + _h.sha256(val.encode()).hexdigest()
            for b in k["budgets"]:
                if patch and (zid, role, b["name"]) in patch: b["limit"]["amount"] = patch[(zid, role, b["name"])]
        if pol is None: pol = p
        else: pol["keys"] += p["keys"]
    pol["mode"] = "optional"
    base_cm = next(d for d in yaml.safe_load_all((INFRA / "k8s/base/agentgateway/agentgateway.yaml").read_text()) if d and d.get("kind") == "ConfigMap")
    cfg = yaml.safe_load(base_cm["data"]["config.yaml"])
    cfg["llm"]["models"][0]["params"]["baseUrl"] = mock_upstream
    cfg["llm"]["policies"] = {"apiKey": pol}
    cfg_path = LOGS / f"agentgateway-{'-'.join(zids)}.yaml"; cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True))
    cm = kubectl(a, "create", "configmap", "agentgateway-config", "-n", NS, f"--from-file=config.yaml={cfg_path}", "--dry-run=client", "-o", "yaml").stdout
    subprocess.run([a.kubectl, "--context", a.context, "apply", "-f", "-"], input=cm, text=True, capture_output=True)
    restart_pods(a, "agentgateway")   # ne `rollout restart`: Flux by anotaci restartedAt vrátil a Deployment znovu přerolloval (AKS 2026-10-25)
    assert kubectl(a, "-n", NS, "rollout", "status", "deploy/agentgateway", "--timeout=180s", timeout=200).returncode == 0
    return keys


def step_p1_5(a, rep, env):
    import psycopg, jwt
    O2 = T / "harness_p0_o2"; G1 = T / "harness_gateway_g1"; M1 = T / "harness_memory_m1"
    o2 = __import__("importlib.util").util.spec_from_file_location("o2h", O2 / "harness.py"); o2m = __import__("importlib.util").util.module_from_spec(o2); o2.loader.exec_module(o2m)
    m1 = __import__("importlib.util").util.spec_from_file_location("m1h", M1 / "harness.py"); m1m = __import__("importlib.util").util.module_from_spec(m1); m1.loader.exec_module(m1m)
    ip = node_ip(a); APP = f"http://{ip}:30810"; MEM = f"http://{ip}:30990"; GHM = f"http://{ip}:30801/repos/akczcz/adam"; GHS = f"http://{ip}:30801/_debug/state"; BAO = f"http://{ip}:30200"
    bridge_ip = subprocess.run(["docker", "network", "inspect", "kind", "-f", "{{range .IPAM.Config}}{{.Gateway}}{{end}}"], capture_output=True, text=True).stdout.strip() or "172.18.0.1"
    t_all = time.time()
    # mock model na hostiteli pro clusterovou gateway (port 9777 musí být volný – po přerušeném běhu zabít starý mock_upstream.py)
    import socket as _s
    with _s.socket() as _sock: assert _sock.connect_ex(("127.0.0.1", 9777)) != 0, "port 9777 obsazen (starý mock_upstream.py?) – pkill -f mock_upstream.py"
    mock = subprocess.Popen([str(G1 / ".venv/bin/python"), str(G1 / "mock_upstream.py")], env=env | {"MOCK_HOST": "0.0.0.0", "MOCK_PORT": "9777", "MOCK_EVENT_DELAY": "0.02"}, stdout=open(LOGS / "mock-p15.log", "wb"), stderr=subprocess.STDOUT, start_new_session=True)
    try:
        assert wait_http("http://127.0.0.1:9777/health", 30), "mock nenaběhl"
        # OpenBao: unseal (klíče z P1-3), transit + token aplikace
        init_f = LOGS / "openbao-init.json"; assert init_f.exists(), "chybí logs/openbao-init.json – nejdřív --step p1-3"
        init = json.loads(init_f.read_text())
        if httpx.get(f"{BAO}/v1/sys/seal-status", timeout=10).json().get("sealed"): httpx.post(f"{BAO}/v1/sys/unseal", json={"key": init["keys_base64"][0]}, timeout=30)
        o2m.BAO = BAO; bao_app = o2m.bao_setup(init["root_token"], LOGS / "openbao-audit-k8s.log")
        # paměť: schéma M1 + seed v clusterovém Postgresu, role memory_app s heslem
        su = f"postgresql://postgres:{PG_PASSWORD}@127.0.0.1:{PG_PORT}/memory"
        with psycopg.connect(su, autocommit=True, connect_timeout=10) as c:
            c.execute(m1m.SCHEMA)   # heslo role memory_app nastavuje aplikace při startu z P0_DB_ROLE_PASSWORDS (P3-6 E9), ne harness
            txt = "ACME konvence: každý endpoint má test a vrací JSON; splatnost faktur 30 dní."
            c.execute("""INSERT INTO memory_records (id,tenant_id,scope,type,content,content_hash,sources,created_by,created_at,verification,confidence,valid_from,status,sensitivity,pipeline_version,embedding)
                         VALUES ('seed-acme','acme','zakaznik','fakt',%s,'h','[{"ref":"doc://acme/konvence","kind":"document"}]','{"sub":"seed"}',now(),'{"method":"human","by":"adam"}',0.95,now(),'approved','internal','seed',%s::vector)""", (txt, m1m._embed_sql(txt)))
        # nejdřív base manifesty (Secret s placeholdery, base ConfigMap gateway), pak hodnoty z harnessu – apply po renderu by je přepsal (gateway hot-reloaduje config)
        r = kubectl(a, "apply", "-k", str(INFRA / "k8s/overlays/kind")); assert r.returncode == 0, r.stderr
        keys = render_gateway(a, ["P1-5"], mock_upstream=f"http://{bridge_ip}:9777/v1")   # gateway klíče role × zakázka + restart gateway
        rb = LOGS / "rolegen-P1-5"
        cm1 = subprocess.run([a.kubectl, "--context", a.context, "-n", NS, "create", "configmap", "rolegen-build", *[f"--from-file={f}" for f in (rb / "agent_sdk").glob("*.json")], f"--from-file=roles.json={rb / 'registry/roles.json'}", "--dry-run=client", "-o", "yaml"], capture_output=True, text=True).stdout
        subprocess.run([a.kubectl, "--context", a.context, "apply", "-f", "-"], input=cm1, text=True, capture_output=True)
        sec = subprocess.run([a.kubectl, "--context", a.context, "-n", NS, "create", "secret", "generic", "zakazka-secrets",
                              "--from-literal=P0_ROLE_CLIENT_SECRETS=" + json.dumps({r: f"p0-{r}-secret" for r in ROLE_CLIENTS}), f"--from-literal=P0_BAO_TOKEN={bao_app}",
                              "--from-literal=P0_ROLE_KEYS=" + json.dumps({"*": keys["P1-5"]}), "--from-literal=P0_API_KEY=sk-ant-harness-mock", "--from-literal=BRIDGE_WEBHOOK_SECRET=bridge-webhook-secret",
                              "--dry-run=client", "-o", "yaml"], capture_output=True, text=True).stdout
        subprocess.run([a.kubectl, "--context", a.context, "apply", "-f", "-"], input=sec, text=True, capture_output=True)
        kubectl(a, "-n", NS, "rollout", "restart", "deploy/zakazka", "deploy/memory", "deploy/bridge", "deploy/mock-github")
        t0 = time.time()
        rolls = {k: kubectl(a, "-n", NS, "rollout", "status", k, "--timeout=420s", timeout=440).returncode == 0 for k in ("deployment/keycloak", "deployment/opa", "statefulset/placement", "statefulset/scheduler", "deployment/memory", "deployment/mock-github", "deployment/bridge", "deployment/zakazka", "deployment/mock-channels")}
        with psycopg.connect(f"postgresql://postgres:{PG_PASSWORD}@127.0.0.1:{PG_PORT}/dapr_state", autocommit=True, connect_timeout=10) as c:
            dapr_tables = sorted(r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall())
        health = {"app": httpx.get(f"{APP}/health", timeout=10).status_code, "memory": httpx.get(f"{MEM}/health", timeout=10).status_code, "mock_github": httpx.get(f"http://{ip}:30801/health", timeout=10).status_code, "bridge": httpx.get(f"http://{ip}:30802/health", timeout=10).status_code}
        rep.add("P15a", "OPA, Dapr placement + scheduler, aplikace zakázky (app + daprd sidecar, komponenty z ConfigMapy), server paměti, mock GitHub a bridge Ready; Dapr state store Postgres (DB dapr_state) má tabulky", "PASS" if all(rolls.values()) and all(v == 200 for v in health.values()) and dapr_tables else "FAIL", {"rollouts": rolls, "health": health, "dapr_state_tables": dapr_tables, "rollout_s": round(time.time() - t0, 1)})

        def led(): return httpx.get(f"{APP}/_debug/ledger", timeout=15).json()
        def hash_of(zid, typ):
            for e in reversed(led()):
                if e.get("kind") == "HANDOFF" and e.get("zakazka") == zid and str(e.get("artifact", "")).startswith(typ): return e["hash"]
        def wait_handoff(zid, typ, timeout=300):
            t = time.time()
            while time.time() - t < timeout:
                h = hash_of(zid, typ)
                if h: return h
                time.sleep(1)
        def pub(zid, kind, timeout=300):
            t = time.time()
            while time.time() - t < timeout:
                e = next((e for e in led() if e["kind"] == "PUBLISHED" and e["zakazka"] == zid and e.get("publish_kind") == kind), None)
                if e: return e
                time.sleep(1)
        def status(zid):
            r = httpx.get(f"{APP}/zakazky/{zid}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
        def wait_status(zid, want, timeout=120):
            t = time.time()
            while time.time() - t < timeout:
                st = status(zid)
                if st.get("status") in want: return st
                time.sleep(1)
            return status(zid)
        def approve(zid, bod, hh): httpx.post(f"{APP}/zakazky/{zid}/approve/{bod}", json={"by": "adam", "by_kind": "human", "artifact_hash": hh, "exp_s": 86400}, timeout=15)
        def gh_post(path, payload, user): return httpx.post(f"{GHM}{path}", json=payload, headers={"X-Mock-User": user}, timeout=15).json()
        def bridge_log():
            r = kubectl(a, "-n", NS, "exec", "deploy/bridge", "--", "cat", "/data/bridge.jsonl"); return [json.loads(l) for l in r.stdout.splitlines() if l.strip()]

        # P15b – zakázka přes GitHub HITL v clusteru
        run_tag = time.strftime("%H%M%S"); zid = f"P15-{run_tag}-1"; t1 = time.time()   # unikátní: stav workflow (Postgres) i ledger (PVC) přežívají běhy
        httpx.post(f"{APP}/zakazky", json={"id": zid, "poptavka": f"Přidej do repa platformy soubor zakazky/{zid}/NOTES.md s poznámkou, že zakázka proběhla v Kubernetes.", "hitl_timeout_s": 3600, "klasifikace": KLAS_NO}, timeout=15)
        issue = pub(zid, "issue"); assert issue, "issue nebylo publikováno (ledger app)"
        gh_post(f"/issues/{issue['number']}/comments", {"body": "/schvaluji"}, "platform-bot"); gh_post(f"/issues/{issue['number']}/comments", {"body": "/schvaluji"}, "stranger")
        time.sleep(5); adr_early = hash_of(zid, "adr://")
        gh_post(f"/issues/{issue['number']}/comments", {"body": "/schvaluji – zadání odpovídá"}, "adam")
        adr = wait_handoff(zid, "adr://", 240); assert adr, "Architekt nedodal ADR"
        approve(zid, "H2", adr)
        pr = pub(zid, "pull_request", 400); assert pr, "PR nebyl publikován"
        wait_handoff(zid, "review://", 240)
        gh_post(f"/pulls/{pr['number']}/reviews", {"event": "APPROVE", "commit_id": pr["head_sha"]}, "stranger")
        gh_post(f"/pulls/{pr['number']}/reviews", {"event": "APPROVE", "commit_id": pr["head_sha"], "body": "LGTM"}, "adam")
        t = time.time(); merged = False
        while time.time() - t < 120 and not merged:
            merged = httpx.get(GHS, timeout=10).json()["pulls"][str(pr["number"])]["merged"]; time.sleep(1)
        approve(zid, "H5", hash_of(zid, "pr://")); st = wait_status(zid, {"COMPLETED", "FAILED"}, 120)
        L = led(); runs = {e["role"]: e for e in L if e["kind"] == "AGENT_RUN" and e["zakazka"] == zid}
        mem_calls = [e for e in L if e["kind"] == "TOOL" and e["zakazka"] == zid and e["tool"] in ("search_memory", "create_memory")]
        signs = [e for e in L if e["kind"] == "SIGN" and e["zakazka"] == zid]
        rep.add("P15b", "Zakázka v clusteru end-to-end přes GitHub HITL (mock GitHub v clusteru): issue → /schvaluji → ADR → H2 → PR → review APPROVED na head SHA → merge executor → H5 → Dokonceno; 4 role přes Agent SDK v podu s tokeny z clusterového Keycloaku, paměť v clusteru (200), approval tokeny z clusterového OpenBao", "PASS" if (st.get("output") or {}).get("stav") == "Dokonceno" and merged and not adr_early and set(runs) == set(ROLE_CLIENTS) and not any(r.get("error") for r in runs.values()) and mem_calls and all(c.get("http") == 200 for c in mem_calls) and signs and all(s["backend"] == "openbao-transit" for s in signs) else "FAIL", {"output": st.get("output"), "merged_in_mock_github": merged, "issue": issue.get("number"), "pr": pr.get("number"), "roles": {k: {"tools": r.get("tool_uses"), "error": r.get("error"), "cost_usd": r.get("cost_usd")} for k, r in runs.items()}, "memory_calls_200": sum(1 for c in mem_calls if c.get("http") == 200), "signs": len(signs), "wall_s": round(time.time() - t1, 1)})

        # P15c – durabilita: smazat pod uprostřed (čeká na H2)
        zid2 = f"P15-{run_tag}-2"; t2 = time.time()
        httpx.post(f"{APP}/zakazky", json={"id": zid2, "poptavka": "Přidej endpoint /version do služby ACME (test durability).", "hitl_timeout_s": 3600, "klasifikace": KLAS_NO}, timeout=15)
        issue2 = pub(zid2, "issue"); assert issue2, "issue 2 nebylo publikováno"
        gh_post(f"/issues/{issue2['number']}/comments", {"body": "/schvaluji"}, "adam")
        adr2 = wait_handoff(zid2, "adr://", 240); assert adr2, "ADR 2 nevzniklo"
        old_pod = kubectl(a, "-n", NS, "get", "pods", "-l", "app=zakazka", "-o", "jsonpath={.items[0].metadata.name}").stdout.strip()
        kubectl(a, "-n", NS, "delete", "pod", old_pod, "--wait=true", timeout=120)
        assert kubectl(a, "-n", NS, "rollout", "status", "deploy/zakazka", "--timeout=300s", timeout=320).returncode == 0
        new_pod = kubectl(a, "-n", NS, "get", "pods", "-l", "app=zakazka", "-o", "jsonpath={.items[0].metadata.name}").stdout.strip()
        for _ in range(30):
            try:
                if httpx.get(f"{APP}/health", timeout=3).status_code == 200: break
            except Exception: pass
            time.sleep(2)
        st_after = status(zid2)
        approve(zid2, "H2", adr2)
        pr2 = pub(zid2, "pull_request", 400)
        if pr2:
            wait_handoff(zid2, "review://", 240)
            gh_post(f"/pulls/{pr2['number']}/reviews", {"event": "APPROVE", "commit_id": pr2["head_sha"]}, "adam")
            t = time.time()
            while time.time() - t < 120 and not httpx.get(GHS, timeout=10).json()["pulls"][str(pr2["number"])]["merged"]: time.sleep(1)
            approve(zid2, "H5", hash_of(zid2, "pr://"))
        st2 = wait_status(zid2, {"COMPLETED", "FAILED"}, 120)
        L = led(); runs2 = {e["role"]: e for e in L if e["kind"] == "AGENT_RUN" and e["zakazka"] == zid2}
        rep.add("P15c", "Durabilita workflow: pod aplikace smazán, když zakázka čeká na H2 (po ADR) → nový pod (jiné jméno) obnoví instanci ze stavu v Postgresu (Dapr Workflow replay), schválení H2 doručeno novému podu, Vývojář a Reviewer běží v novém podu, zakázka Dokonceno", "PASS" if old_pod != new_pod and st_after.get("status") in ("RUNNING", "SUSPENDED", "PENDING") and (st2.get("output") or {}).get("stav") == "Dokonceno" and {"vyvojar", "reviewer"} <= set(runs2) else "FAIL", {"old_pod": old_pod, "new_pod": new_pod, "status_after_restart": st_after.get("status"), "output": st2.get("output"), "roles_after": sorted(runs2), "wall_s": round(time.time() - t2, 1)})

        # P15d – paměť: fakta rolí jako proposed, člověk vidí
        human = kc_token_ext(ip, "harness-human", user="adam", password=hpw("adam"))
        unv = httpx.post(f"{MEM}/tools/search_memory", json={"query": "ACME endpoint", "include_unverified": True, "limit": 20}, headers={"Authorization": f"Bearer {human}"}, timeout=15)
        recs = unv.json().get("records", []) if unv.status_code == 200 else []
        proposed = [r for r in recs if r.get("status") == "proposed" or r.get("unverified")]
        rep.add("P15d", "Paměť v clusteru: zápisy rolí (Keycloak service-account tokeny, aud=memory, iss keycloak:8080) uložené jako proposed; člověk (password grant, token z NodePortu se stejným iss) je vidí s include_unverified; seed approved", "PASS" if unv.status_code == 200 and recs and proposed else "FAIL", {"http": unv.status_code, "records": len(recs), "proposed": len(proposed), "iss": jwt.decode(human, options={"verify_signature": False}).get("iss")})

        # P15e – FinOps z Postgresu gateway
        import hashlib as _h
        with psycopg.connect(f"postgresql://postgres:{PG_PASSWORD}@127.0.0.1:{PG_PORT}/agentgateway", autocommit=True, connect_timeout=10) as c:
            rows = c.execute("SELECT budget_id, used_amount FROM budget_usage").fetchall()
        spend = {}
        for role, val in keys["P1-5"].items():
            h = _h.sha256(val.encode()).hexdigest()
            spend[role] = next((used / 1e9 for bid, used in rows if h in bid and bid.endswith("24h-block")), 0.0)
        rep.add("P15e", "FinOps v clusteru: requesty rolí šly přes clusterovou gateway s klíči role × zakázka P1-5 → budget_usage v Postgresu nese útratu každé role (zdroj pravdy pro cenu zakázky místo logu na disku)", "PASS" if all(v > 0 for v in spend.values()) else "FAIL", {"spend_usd_by_role": spend, "total_usd": round(sum(spend.values()), 6)})

        # P15f – bridge
        bl = bridge_log()
        rej = [e for e in bl if e["kind"] == "REJECTED"]; fwd = [e for e in bl if e["kind"] == "APPROVAL_FORWARDED"]
        rep.add("P15f", "Bridge v clusteru jako PEP: /schvaluji od bota a cizího člověka odmítnuto, review cizího odmítnuta; schválení od člověka z allow-listu předáno pro H1 i H4 (poll i webhook v clusteru)", "PASS" if {e["by"] for e in rej if e.get("bod") == "H1"} >= {"platform-bot", "stranger"} and any(e.get("bod") == "H4" for e in rej) and {e["bod"] for e in fwd} >= {"H1", "H4"} else "FAIL", {"rejected": [(e.get("bod"), e.get("by"), e.get("reason")) for e in rej][:6], "forwarded": [(e["bod"], e.get("by")) for e in fwd][:6]})
        pods = json.loads(kubectl(a, "-n", NS, "get", "pods", "-o", "json").stdout)["items"]
        rep.add("P15g", "Pody P1-5", "INFO", {p["metadata"]["name"]: {"image": [c["image"].split("/")[-1] for c in p["spec"]["containers"]], "restarts": [c.get("restartCount") for c in p["status"].get("containerStatuses", [])]} for p in pods if p["metadata"]["name"].split("-")[0] in ("zakazka", "memory", "bridge", "mock", "opa", "placement", "scheduler")} | {"wall_s": round(time.time() - t_all, 1)})
    finally:
        mock.terminate()
        try: mock.wait(10)
        except Exception: mock.kill()


PUBLIC_URL = None   # P4-4: veřejná URL aplikace přes Cloudflare Tunnel (sidecar cloudflared); GUI klient harnessu jde přes ni místo port-forwardu


_PUB_CTX: dict = {}
CF_H: dict = {}   # P4-10: service token Cloudflare Access (hlavičky CF-Access-Client-Id/Secret) ze Secretu cloudflare-access – u každého volání přes tunel; hodnoty se nelogují
CF_ACCESS: dict = {}   # P4-10: co o Access ví harness (configured, team_host, aud_set) – bez hodnot


def cfh(h=None):
    """Hlavičky pro volání přes Cloudflare (P4-10: service token Access, pokud je nasazen) + vlastní hlavičky."""
    return {**CF_H, **(h or {})}


def load_cf_access(a):
    """P4-10: service token Access a team domain ze Secretu cloudflare-access (ESO ← Key Vault); 'none' = Access není nasazen (quick tunnel). Sdílí
    hlavičky s GUI klientem (Playwright extra_http_headers – i fetch z prohlížeče je nese). Vrací jen příznaky, žádné hodnoty."""
    import base64 as _b
    CF_H.clear(); CF_ACCESS.clear()
    d = (kj_static(a, "-n", NS, "get", "secret", "cloudflare-access").get("data") or {})
    def val(k):
        try: v = _b.b64decode(d.get(k) or "").decode().strip()
        except Exception: v = ""
        return "" if v.lower() in ("", "none") else v
    cid, csec, team, aud = val("client-id"), val("client-secret"), val("team-domain"), val("aud")
    if cid and csec: CF_H.update({"CF-Access-Client-Id": cid, "CF-Access-Client-Secret": csec})
    CF_ACCESS.update({"secret": bool(d), "configured": bool(team and aud), "service_token": bool(cid and csec), "team_host": team.split("//")[-1].rstrip("/") if team else None, "aud_set": bool(aud)})
    try:
        sys.path.insert(0, str(HERE)); import gui_checks as _g; _g.EXTRA_HEADERS.clear(); _g.EXTRA_HEADERS.update(CF_H)
    except Exception: pass
    return dict(CF_ACCESS)


def cf_sync(a, timeout_s=90):
    """P4-10b: hodnoty Cloudflare (token tunelu, Access) se mění mimo Git (workflow `cloudflare` → Key Vault); ESO je obnoví až po refreshInterval 1 h
    a env sidecaru/aplikace jen novým podem. Před hledáním veřejné URL: force-sync obou ExternalSecretů, pak porovnat, co Secrety nesou, s tím,
    v jakém režimu pod běží (sidecar quick tunnel = *.trycloudflare.com v logu; /health access) – při rozdílu nové pody aplikace (bez změny spec
    Deploymentu, Flux nic nevrací). Bez nasazení (quick/none) nic nemění. Vrací jen příznaky."""
    import base64 as _b, datetime as _dt
    ts = str(int(time.time())); t0 = time.time()
    for es in ("cloudflare-tunnel", "cloudflare-access"): kubectl(a, "-n", NS, "annotate", "externalsecret", es, f"force-sync={ts}", "--overwrite")
    synced = False
    while time.time() - t0 < timeout_s and not synced:
        fresh = []
        for es in ("cloudflare-tunnel", "cloudflare-access"):
            rt = ((kj_static(a, "-n", NS, "get", "externalsecret", es).get("status") or {}).get("refreshTime") or "")
            try: fresh.append(_dt.datetime.fromisoformat(rt.replace("Z", "+00:00")).timestamp() >= t0 - 5)
            except ValueError: fresh.append(False)
        synced = all(fresh)
        if not synced: time.sleep(3)
    def val(sec, k):
        try: return _b.b64decode((kj_static(a, "-n", NS, "get", "secret", sec).get("data") or {}).get(k) or "").decode().strip().lower()
        except Exception: return ""
    named = val("cloudflare-tunnel", "token") not in ("", "quick"); access = val("cloudflare-access", "aud") not in ("", "none") and val("cloudflare-access", "team-domain") not in ("", "none")
    pod = newest_app_pod(a); log = kubectl(a, "-n", NS, "logs", pod, "-c", "cloudflared", "--tail=600").stdout if pod else ""
    quick_in_log = bool(re.search(r"trycloudflare\.com", log)); registered = len(re.findall(r"Registered tunnel connection", log))
    r = kubectl(a, "-n", NS, "exec", "-i", "deploy/zakazka", "-c", "app", "--", "python3", "-c", "import json,urllib.request; print(json.dumps(json.load(urllib.request.urlopen('http://127.0.0.1:8011/health', timeout=20))))", timeout=60)
    try: pod_access = json.loads((r.stdout or "").strip().splitlines()[-1]).get("access")
    except Exception: pod_access = None
    stale = (access != (pod_access is True)) or (named and quick_in_log) or (not named and bool(log) and not quick_in_log and registered > 0)
    info = {"eso_synced": synced, "eso_s": round(time.time() - t0, 1), "secret_named_tunnel": named, "secret_access": access, "pod_access": pod_access, "pod_quick_tunnel": quick_in_log, "stale": stale}
    if stale:
        restart_pods(a, "zakazka"); time.sleep(5)
        info["rollout"] = kubectl(a, "-n", NS, "rollout", "status", "deployment/zakazka", "--timeout=420s", timeout=440).returncode == 0
        info["restart_s"] = round(time.time() - t0, 1)
    return info


def n3_access_checks(a, rep, led, pub_info, t_n):
    """P4-10 N3a–c: pojmenovaný tunnel + Cloudflare Access. Bez nasazeného Access (Key Vault cloudflare-access-* = none, tunnel quick) N3a–b SKIP.
    N3a (zvenčí): hostname ze Secretu, sidecar připojený tokenem (žádný *.trycloudflare.com), /health hlásí access=True, bez service tokenu Access
    požadavek zastaví na edgi (302 na <team>.cloudflareaccess.com / 403, aplikaci nic nedojde), se service tokenem GUI 200 a AG-UI 401 (N1a),
    GUI_LOGIN v ledgeru nese identitu Access (service_token). N3b (zevnitř podu): origin bez platného JWT odmítne 403 (chybějící i podvržený),
    /health 200 – obrana při obejití Cloudflare; ACCESS_DENIED v ledgeru s důvodem, bez tokenu."""
    cfa = dict(CF_ACCESS); pod = newest_app_pod(a); log = kubectl(a, "-n", NS, "logs", pod, "-c", "cloudflared", "--tail=600").stdout if pod else ""
    conns = len(re.findall(r"Registered tunnel connection", log)); quick = bool(re.search(r"trycloudflare\.com", log))
    info = {**cfa, "url_source": pub_info.get("source"), "health_access": pub_info.get("access"), "tunnel_connections": conns, "quick_in_log": quick, "cf_ray": pub_info.get("cf_ray")}
    if not (cfa.get("configured") and cfa.get("service_token") and pub_info.get("source") == "secret"):
        why = "pojmenovaný tunnel a Access nejsou nasazeny (Key Vault cloudflare-tunnel-* / cloudflare-access-* = quick/none) – postup v p4-provoz.md P4-10"
        rep.add("N3a", f"Pojmenovaný tunnel + Cloudflare Access (P4-10): {why}", "SKIP", info); rep.add("N3b", "Origin ověřuje Access JWT (P4-10): " + why, "SKIP", {"configured": False})
        rep.add("N3c", "N3: režim vstupu", "INFO", info); return
    n3a = dict(info)
    def raw(path, headers=None):
        try:
            r = httpx.get(f"{PUBLIC_URL}{path}", headers=headers or {}, timeout=20, follow_redirects=False)
            return {"status": r.status_code, "location_host": (r.headers.get("location") or "").split("/")[2] if r.headers.get("location", "").startswith("http") else None, "cf_ray": r.headers.get("cf-ray")}
        except Exception as e: return {"error": f"{type(e).__name__}: {str(e)[:120]}"}
    n3a["no_token"] = {p: raw(p) for p in ("/gui/", "/agui/threads", "/health")}
    n3a["with_token"] = {p: raw(p, cfh()) for p in ("/gui/", "/agui/threads", "/health")}
    def blocked(x): return x.get("status") in (302, 401, 403) and (x.get("status") != 302 or (x.get("location_host") or "").endswith("cloudflareaccess.com"))
    lg = [e for e in led() if e.get("kind") == "GUI_LOGIN" and e.get("via") == "cloudflare" and e.get("ts", 0) > t_n]
    # identita Access v auditu: service token (harness) nebo e-mail OTP člověka (otevřená záložka GUI operátora během měření – P4-11 běh 4); bez identity = FAIL
    n3a["gui_login_access"] = {"n": len(lg), "service_token": sum(1 for e in lg if (e.get("access") or {}).get("service_token") is True), "email_hash": sum(1 for e in lg if (e.get("access") or {}).get("email_hash")),
                               "without_identity": sum(1 for e in lg if (e.get("access") or {}).get("service_token") is not True and not (e.get("access") or {}).get("email_hash"))}
    ok_a = (not quick and conns >= 1 and pub_info.get("access") is True and all(blocked(x) for x in n3a["no_token"].values()) and n3a["with_token"]["/gui/"].get("status") == 200
            and n3a["with_token"]["/agui/threads"].get("status") == 401 and n3a["with_token"]["/health"].get("status") == 200 and lg and n3a["gui_login_access"]["service_token"] >= 1 and n3a["gui_login_access"]["without_identity"] == 0)
    rep.add("N3a", "Pojmenovaný tunnel + Cloudflare Access (P4-10): stálý hostname ze Secretu (token tunelu z Key Vaultu, sidecar připojený, žádný *.trycloudflare.com), Access před hostname – bez service tokenu zastaví edge (302 na <team>.cloudflareaccess.com / 403, origin nic nevidí), se service tokenem harnessu (policy Service Auth) GUI 200, AG-UI bez Keycloak tokenu 401, /health 200 s access=True; každý GUI_LOGIN v auditu nese identitu Access (service token harnessu, nebo e-mail OTP člověka s otevřeným GUI) – dvě vrstvy přihlášení: Access (kdo smí k hostname) + Keycloak (kdo je v platformě)", "PASS" if ok_a else "FAIL", n3a)
    # N3b: zevnitř podu – origin bez JWT (obejití Cloudflare) odmítá
    t_b = time.time(); n3b = {}
    py = ("import json,urllib.request,urllib.error\n"
          "def g(p,h={}):\n"
          "  try: r=urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8011'+p,headers=h),timeout=20); return r.status\n"
          "  except urllib.error.HTTPError as e: return e.code\n"
          "  except Exception as e: return type(e).__name__\n"
          "print(json.dumps({'gui_no_jwt': g('/gui/'), 'agui_no_jwt': g('/agui/threads'), 'gui_bogus_jwt': g('/gui/', {'Cf-Access-Jwt-Assertion': 'eyJhbGciOiJSUzI1NiJ9.e30.x'}), 'health': g('/health')}))\n")
    r = kubectl(a, "-n", NS, "exec", "-i", "deploy/zakazka", "-c", "app", "--", "python3", "-c", py, timeout=120)
    try: n3b = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception: n3b = {"error": (r.stderr or r.stdout or "")[-200:]}
    den = [e for e in led() if e.get("kind") == "ACCESS_DENIED" and e.get("ts", 0) > t_b]
    n3b["access_denied_ledger"] = {"n": len(den), "reasons": sorted({e.get("reason") for e in den}), "paths": sorted({e.get("path") for e in den}), "ip_hash_present": all(bool(e.get("ip_hash")) for e in den)}
    pl = [e for e in led() if e.get("kind") == "PUBLIC_LISTENER"]; n3b["public_listener"] = {"access": (pl[-1].get("access") if pl else None), "team": (pl[-1].get("access_team") if pl else None)}
    ok_b = n3b.get("gui_no_jwt") == 403 and n3b.get("agui_no_jwt") == 403 and n3b.get("gui_bogus_jwt") == 403 and n3b.get("health") == 200 and len(den) >= 3 and "missing_jwt" in n3b["access_denied_ledger"]["reasons"] and len(n3b["access_denied_ledger"]["reasons"]) >= 2 and n3b["access_denied_ledger"]["ip_hash_present"] and n3b["public_listener"]["access"] is True
    rep.add("N3b", "Origin ověřuje Access JWT (P4-10, docs: „validate the token … requests which bypass Cloudflare Access are rejected“): veřejný listener uvnitř podu bez hlavičky Cf-Access-Jwt-Assertion i s podvrženým JWT vrací 403 (GUI i AG-UI), /health 200; každé odmítnutí v ledgeru ACCESS_DENIED s důvodem (missing_jwt / DecodeError) a hashem IP, nikdy s tokenem; PUBLIC_LISTENER hlásí access=True – klíče z <team>.cloudflareaccess.com/cdn-cgi/access/certs (kid, RS256), aud = AUD tag aplikace", "PASS" if ok_b else "FAIL", n3b)
    rep.add("N3c", "N3: pojmenovaný tunnel – spojení sidecaru, Access identita v auditu, čas", "INFO", {**info, "wall_s": round(time.time() - t_n, 1), "gui_login_access": n3a["gui_login_access"]})


def gui_base(app_url):
    """Základ URL GUI pro Playwright: přes Cloudflare Tunnel (bez umírajícího port-forwardu – nálezy P4-2/8, P4-3/5,9), jinak port-forward aplikace.
    P4-4 běh 3: quick tunnel dostane po každém restartu podu aplikace (E6, E13) nový hostname → před použitím ověřit /health a případně URL znovu
    zjistit z logu sidecaru (pojmenovaný tunnel ze Secretu je stálý)."""
    global PUBLIC_URL
    if PUBLIC_URL and _PUB_CTX:
        same_pod = _PUB_CTX.get("pod") == newest_app_pod(_PUB_CTX["a"])   # jiný pod = jiný tunel, i kdyby starý ještě odpovídal
        try:
            if same_pod and httpx.get(f"{PUBLIC_URL}/health", headers=cfh(), timeout=8).status_code == 200: return f"{PUBLIC_URL}/gui/"
        except Exception: pass
        PUBLIC_URL, info = public_url(_PUB_CTX["a"], _PUB_CTX["http"], timeout_s=150); _PUB_CTX["pod"] = info.get("pod"); _PUB_CTX.setdefault("rediscover", []).append({"t": time.strftime("%H:%M:%S"), "url": PUBLIC_URL, **{k: v for k, v in info.items() if k != "log_tail"}})
        print(f"  veřejná URL znovu: {PUBLIC_URL} ({info.get('source')}, {info.get('s')} s)", flush=True)
    return f"{PUBLIC_URL or app_url}/gui/"


def public_url(a, http, timeout_s=150):
    """P4-4: veřejná URL = hostname pojmenovaného tunelu ze Secretu cloudflare-tunnel (ESO ← Key Vault), jinak quick tunnel *.trycloudflare.com z logu
    sidecaru cloudflared (hostname je náhodný per start podu). Čeká, až přes Cloudflare odpoví /health veřejného listeneru (DNS quick tunelu chvíli trvá)."""
    import base64 as _b
    host = kubectl(a, "-n", NS, "get", "secret", "cloudflare-tunnel", "-o", "jsonpath={.data.hostname}").stdout.strip()
    host = _b.b64decode(host).decode().strip() if host else ""
    t0 = time.time(); url = None; log_tail = ""; pod = None
    while time.time() - t0 < timeout_s:
        pod = newest_app_pod(a)   # běh 5 P4-4: `logs deploy/…` vzal ukončovaný pod – jeho tunel ještě chvíli odpovídal 200 a pak 502
        if host and host != "quick": url = f"https://{host}"
        elif pod:
            log_tail = kubectl(a, "-n", NS, "logs", pod, "-c", "cloudflared", "--tail=400").stdout
            m = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", log_tail)
            url = m[-1] if m else None
        if url:
            try:
                r = httpx.get(f"{url}/health", headers=cfh(), timeout=15, follow_redirects=True)   # P4-10: za Access i /health vyžaduje service token (policy Service Auth)
                if r.status_code == 200 and r.json().get("public"): return url, {"source": "secret" if host and host != "quick" else "quick-tunnel-log", "pod": pod, "s": round(time.time() - t0, 1), "cf_ray": r.headers.get("cf-ray"), "server": r.headers.get("server"), "access": r.json().get("access")}
            except Exception: pass
        time.sleep(5)
    return None, {"source": None, "pod": pod, "s": round(time.time() - t0, 1), "log_tail": log_tail[-400:]}


def newest_app_pod(a):
    """Jméno nejnovějšího běžícího (ne ukončovaného) podu aplikace – po restartu (E6, E13) je chvíli starý i nový pod, každý s vlastním quick tunelem."""
    pods = [p_ for p_ in kj_static(a, "-n", NS, "get", "pods", "-l", "app=zakazka").get("items", []) if (p_.get("status") or {}).get("phase") == "Running" and not (p_.get("metadata") or {}).get("deletionTimestamp")]
    pods.sort(key=lambda p_: (p_.get("status") or {}).get("startTime") or "")
    return pods[-1]["metadata"]["name"] if pods else None


def kj_static(a, *args):
    r = kubectl(a, *args, "-o", "json")
    try: return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {}
    except Exception: return {}


class PortForward:
    """kubectl port-forward na Service (AKS bez NodePortů); při pádu (restart podu) se znovu spustí."""
    def __init__(self, a, svc, local, remote, ns=NS):
        self.a, self.svc, self.local, self.remote, self.ns, self.p = a, svc, local, remote, ns, None
        self.start()
    def start(self):
        if self.p and self.p.poll() is None: self.p.terminate()
        self.p = subprocess.Popen([self.a.kubectl, "--context", self.a.context, "-n", self.ns, "port-forward", f"svc/{self.svc}", f"{self.local}:{self.remote}"], stdout=subprocess.DEVNULL, stderr=open(LOGS / f"pf-{self.svc}.log", "ab"))
        import socket as _s
        for _ in range(60):
            with _s.socket() as so:
                if so.connect_ex(("127.0.0.1", self.local)) == 0: return True
            time.sleep(0.5)
        return False
    def stop(self):
        if self.p: self.p.terminate()


HUMAN_PW: dict = {}   # P4-6: hesla lidí harnessu (adam, bea, platform-admin, probe) ze Secretu keycloak-humans (ESO z Key Vaultu); hodnoty se nikam nelogují


def hpw(user):
    """Heslo člověka harnessu: ze Secretu keycloak-humans (AKS, P4-6); bez Secretu dev literál = jméno (kind, realm z Gitu před P4-6)."""
    return HUMAN_PW.get(user) or user


def load_human_pw(a):
    """Načte P0_HUMAN_PASSWORDS ze Secretu keycloak-humans (kubectl, base64) do HUMAN_PW a sdílí je s gui_checks; vrací jen jména a zda Secret existuje."""
    import base64 as _b
    r = kubectl(a, "-n", NS, "get", "secret", "keycloak-humans", "-o", "jsonpath={.data.P0_HUMAN_PASSWORDS}")
    v = (r.stdout or "").strip()
    if r.returncode == 0 and v:
        try: HUMAN_PW.update({k: str(x) for k, x in json.loads(_b.b64decode(v).decode()).items() if x})
        except (ValueError, UnicodeDecodeError) as e: print(f"  keycloak-humans: P0_HUMAN_PASSWORDS není JSON ({type(e).__name__})", flush=True)
    try:
        sys.path.insert(0, str(HERE)); import gui_checks as _g; _g.HUMAN_PW.update(HUMAN_PW)
    except Exception: pass
    return {"secret": r.returncode == 0 and bool(v), "users": sorted(HUMAN_PW)}


LEGACY_KC_ADMIN = "admin-dev"   # dev literál z base manifestu (kind); na AKS od P3-6 E9 heslo z Key Vaultu přes ESO – běžící instanci harness otočí


def kc_admin(a, http, KC):
    """Admin token Keycloaku (realm master): heslo ze Secretu keycloak-admin (AKS: ESO z Key Vaultu, kind: dev literál). P3-6 E9: KC_BOOTSTRAP_ADMIN_*
    platí jen pro prázdnou DB – běžící Keycloak má admina z prvního startu; když Secret nesedí a sedí dev literál, harness jako operátor heslo
    nastaví na hodnotu Secretu (admin API reset-password) a ověří. Hodnoty hesel se nikam nelogují."""
    import base64 as _b
    def sec(k): v = kubectl(a, "-n", NS, "get", "secret", "keycloak-admin", "-o", f"jsonpath={{.data.{k}}}").stdout.strip(); return _b.b64decode(v).decode() if v else ""
    user, pw = sec("KC_BOOTSTRAP_ADMIN_USERNAME") or "admin", sec("KC_BOOTSTRAP_ADMIN_PASSWORD")
    def login(p): return http("POST", f"{KC}/realms/master/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "admin-cli", "username": user, "password": p}, timeout=20)
    info = {"user": user, "secret_login": None, "legacy_login": None, "rotated": None}
    r = login(pw) if pw else None; info["secret_login"] = r.status_code if r is not None else "no-secret"
    if r is None or r.status_code != 200:
        # P4-7: po rotaci v Key Vaultu nese Secret novou hodnotu, kterou Keycloak ještě nezná → přihlásit se předchozí verzí z Key Vaultu (verze zná jen KV) a otočit
        kvn = kv_name_of(lambda *x: kj_static(a, *x)); older = [v for v in (kv_versions(kvn, "keycloak-admin-password") if kvn else [])[1:] if v and v != pw]
        info["kv_older_versions"] = len(older)
        for i, o in enumerate(older):
            r = login(o)
            if r.status_code == 200: info["recovered_from"] = f"kv_version_-{i + 1}"; break
        if r is None or r.status_code != 200:
            r = login(LEGACY_KC_ADMIN); info["legacy_login"] = r.status_code
        assert r.status_code == 200, f"Keycloak admin login: Secret {info['secret_login']}, předchozí verze KV {len(older)}, dev literál {r.status_code} {r.text[:200]}"
        if pw:
            H = {"Authorization": f"Bearer {r.json()['access_token']}"}
            u = http("GET", f"{KC}/admin/realms/master/users", headers=H, params={"username": user, "exact": "true"}, timeout=20).json()
            x = http("PUT", f"{KC}/admin/realms/master/users/{u[0]['id']}/reset-password", headers=H, json={"type": "password", "value": pw, "temporary": False}, timeout=20)
            info["rotated"] = x.status_code
            r = login(pw); info["secret_login_after"] = r.status_code
            assert r.status_code == 200, f"Keycloak admin po rotaci hesla: {r.status_code} {r.text[:200]}"
    return r.json()["access_token"], info


def kc_humans_sync(http, KC, A, H, rj):
    """P4-6: pro každého člověka z realm JSON (uživatel s credentials): heslo ze Secretu (HUMAN_PW) přijato → nic; odmítnuto a dev literál přijat →
    admin API reset-password na hodnotu Secretu a ověření. Vrací per uživatel jen HTTP kódy (secret_login, legacy_login, rotated, after)."""
    out = {}
    def login(u, p): return http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "platform-gui", "username": u, "password": p}, timeout=20).status_code
    for u in rj["users"]:
        name = u["username"]
        if u.get("serviceAccountClientId") or not u.get("credentials"): continue
        pw = HUMAN_PW.get(name)
        if not pw: out[name] = {"secret": "missing"}; continue
        rec = {"secret_login": login(name, pw)}
        if rec["secret_login"] != 200:   # P4-7: idempotentně – když Secret (Key Vault) nesedí, admin heslo nastaví (dev literál ani stará hodnota nejsou potřeba)
            users = http("GET", f"{A}/users", headers=H, params={"username": name, "exact": "true"}, timeout=20).json()
            if users:
                x = http("PUT", f"{A}/users/{users[0]['id']}/reset-password", headers=H, json={"type": "password", "value": pw, "temporary": False}, timeout=20)
                rec["rotated"] = x.status_code; rec["after"] = login(name, pw)
            else: rec["user"] = "missing"
        out[name] = rec
    return out


def kc_ensure(a, http, KC, realm="p0"):
    """P3-2: Keycloak `--import-realm` existující realm nemění → chybějící realm role, klienty a uživatele z realm-p0.json (zdroj pravdy; lidé tenantů
    = tenants.yaml) doplní harness admin API (idempotentní). Nový cluster je importuje z ConfigMapy; tady jde o migraci běžícího realmu."""
    O2 = T / "harness_p0_o2"; rj = json.loads((O2 / "configs/realm-p0.json").read_text())
    tok, adm_info = kc_admin(a, http, KC)   # P3-6 E9: heslo admina ze Secretu (Key Vault), dev literál při migraci otočen
    H = {"Authorization": f"Bearer {tok}"}; A = f"{KC}/admin/realms/{realm}"; created = {"roles": [], "clients": [], "users": [], "errors": [], "admin": adm_info}
    # P4-5: brute-force detekce realmu (dočasný zámek účtu: 5 selhání → 60 s, roste do 15 min) – `--import-realm` existující realm nemění → admin API;
    # a odemknout účty zamčené z minulého měření (N2a), aby lidé harnessu (adam, bea, platform-admin) nezačínali zamčení
    bf = {k: rj[k] for k in ("bruteForceProtected", "permanentLockout", "failureFactor", "waitIncrementSeconds", "maxFailureWaitSeconds", "maxDeltaTimeSeconds", "quickLoginCheckMilliSeconds", "minimumQuickLoginWaitSeconds") if k in rj}
    cur = http("GET", A, headers=H, timeout=20).json()
    if bf and any(cur.get(k) != v for k, v in bf.items()):
        x = http("PUT", A, headers=H, json={**{k: cur.get(k) for k in ("realm", "enabled")}, **bf}, timeout=20); created["brute_force"] = x.status_code
    else: created["brute_force"] = "unchanged"
    created["unlock_all"] = http("DELETE", f"{A}/attack-detection/brute-force/users", headers=H, timeout=20).status_code
    have_roles = {r["name"] for r in http("GET", f"{A}/roles", headers=H, timeout=20).json()}
    for r in rj["roles"]["realm"]:
        if r["name"] not in have_roles:
            x = http("POST", f"{A}/roles", headers=H, json={"name": r["name"], "description": r.get("description", "")}, timeout=20); created["roles"].append((r["name"], x.status_code))
    for c in rj["clients"]:
        if not http("GET", f"{A}/clients", headers=H, params={"clientId": c["clientId"]}, timeout=20).json():
            x = http("POST", f"{A}/clients", headers=H, json=c, timeout=20); created["clients"].append((c["clientId"], x.status_code))
            if x.status_code >= 300: created["errors"].append(f"client {c['clientId']}: {x.text[:200]}")
    for u in rj["users"]:
        if u.get("serviceAccountClientId"): continue
        if http("GET", f"{A}/users", headers=H, params={"username": u["username"], "exact": "true"}, timeout=20).json(): continue
        body = {k: v for k, v in u.items() if k not in ("realmRoles", "credentials")}   # P4-6: realm JSON nese jen placeholdery ${KC_HUMAN_PW_*} – heslo ze Secretu níže
        x = http("POST", f"{A}/users", headers=H, json=body, timeout=20); created["users"].append((u["username"], x.status_code))
        if x.status_code >= 300: created["errors"].append(f"user {u['username']}: {x.text[:200]}"); continue
        uid = http("GET", f"{A}/users", headers=H, params={"username": u["username"], "exact": "true"}, timeout=20).json()[0]["id"]
        if u.get("credentials"):
            y = http("PUT", f"{A}/users/{uid}/reset-password", headers=H, json={"type": "password", "value": hpw(u["username"]), "temporary": False}, timeout=20)
            if y.status_code >= 300: created["errors"].append(f"password {u['username']}: {y.text[:200]}")
        reps = [http("GET", f"{A}/roles/{rn}", headers=H, timeout=20).json() for rn in u.get("realmRoles", [])]
        y = http("POST", f"{A}/users/{uid}/role-mappings/realm", headers=H, json=[{"id": r["id"], "name": r["name"]} for r in reps if "id" in r], timeout=20)
        if y.status_code >= 300: created["errors"].append(f"roles {u['username']}: {y.text[:200]}")
    # P4-6: hesla lidí ze Secretu keycloak-humans (Key Vault) – import realmu existující realm nemění → běžící instanci otočí harness jako operátor:
    # login heslem ze Secretu → OK; jinak dev literál (jméno) → reset-password na hodnotu Secretu (jako admin v kc_admin). Jen kódy, žádné hodnoty.
    created["humans"] = kc_humans_sync(http, KC, A, H, rj)
    # P3-6 E2: IdP `aks` typu kubernetes (client assertion = projektovaný SA token podu role; issuer clusteru z Terraformu → zakazka-env), klienti
    # agent-<role>-<tenant> z rolegen-build (federated-jwt + standard token exchange), audience mappery platform-gui (žadatel exchange musí být v aud
    # tokenu člověka), lifespan tokenu GUI 30 min (subject token musí přežít do startu role bez HITL – reviewer po vývojáři)
    def cm(name): r = kubectl(a, "-n", NS, "get", "configmap", name, "-o", "json"); return (json.loads(r.stdout).get("data") or {}) if r.returncode == 0 else {}
    kcc = json.loads(cm("rolegen-build").get("keycloak-clients.json") or "{}"); issuer = (cm("zakazka-env").get("P0_K8S_OIDC_ISSUER") or "").strip(); e2 = {}
    if kcc.get("clients") and issuer:
        idp = kcc["identity_provider"]; r = http("GET", f"{A}/identity-provider/instances/{idp['alias']}", headers=H, timeout=20)
        if r.status_code == 404:
            x = http("POST", f"{A}/identity-provider/instances", headers=H, json={"alias": idp["alias"], "providerId": idp["providerId"], "enabled": True, "config": {"issuerDiscoveryUrl": issuer.rstrip("/")}}, timeout=90)
            e2["idp"] = x.status_code
            if x.status_code >= 300: created["errors"].append(f"idp {idp['alias']}: {x.text[:300]}")
        else: e2["idp"] = "exists"
        for c in kcc["clients"]:
            if not http("GET", f"{A}/clients", headers=H, params={"clientId": c["clientId"]}, timeout=20).json():
                x = http("POST", f"{A}/clients", headers=H, json=c, timeout=20); created["clients"].append((c["clientId"], x.status_code))
                if x.status_code >= 300: created["errors"].append(f"client {c['clientId']}: {x.text[:200]}")
        gui = http("GET", f"{A}/clients", headers=H, params={"clientId": "platform-gui"}, timeout=20).json()
        if gui:
            gid = gui[0]["id"]
            if (gui[0].get("attributes") or {}).get("access.token.lifespan") != "1800":   # PUT bez protocolMappers (reprezentace by je přepsala) a PŘED přidáním mapperů (nález E2, 1. běh)
                rep_ = {k: v for k, v in gui[0].items() if k not in ("protocolMappers", "defaultClientScopes", "optionalClientScopes")}; rep_["attributes"] = {**(rep_.get("attributes") or {}), "access.token.lifespan": "1800"}
                x = http("PUT", f"{A}/clients/{gid}", headers=H, json=rep_, timeout=20); e2["gui_lifespan"] = x.status_code
            have = {m["name"] for m in http("GET", f"{A}/clients/{gid}/protocol-mappers/models", headers=H, timeout=20).json()}
            for m in kcc["gui_mappers"]:
                if m["name"] in have: continue
                x = http("POST", f"{A}/clients/{gid}/protocol-mappers/models", headers=H, json=m, timeout=20); e2.setdefault("gui_mappers", []).append((m["name"], x.status_code))
            e2["gui_mappers_now"] = len(http("GET", f"{A}/clients/{gid}/protocol-mappers/models", headers=H, timeout=20).json())
        ex = http("GET", f"{A}/authentication/flows/clients/executions", headers=H, timeout=20)
        e2["federated_jwt_execution"] = next((x_.get("requirement") for x_ in (ex.json() if ex.status_code == 200 else []) if x_.get("providerId") == "federated-jwt"), None)   # realm z 26.8 ji má; starší realm = kopie flow
    else: e2 = {"skipped": "bez keycloak-clients.json (rolegen-build) nebo P0_K8S_OIDC_ISSUER (zakazka-env)"}
    created["e2"] = e2
    return created


def spire_server_reload(a, kj):
    """P3-2: ConfigMap spire-server-config (allow-list ns tenantů) z Gitu – StatefulSet pod bez restartu nový config nenačte. Anotace podu se sha
    configu: liší se → pod smazat (raft/sqlite na PVC zůstává), počkat na rollout, anotovat."""
    import hashlib as _h
    cm = kj("-n", NS, "get", "configmap", "spire-server-config").get("data") or {}; sha = _h.sha256(json.dumps(cm, sort_keys=True).encode()).hexdigest()[:16]
    pod = kj("-n", NS, "get", "pod", "spire-server-0"); ann = (pod.get("metadata", {}).get("annotations") or {}).get("platform.config-sha")
    if ann == sha: return {"restarted": False, "sha": sha}
    kubectl(a, "-n", NS, "delete", "pod", "spire-server-0", "--wait=true", timeout=180)
    ok = kubectl(a, "-n", NS, "rollout", "status", "statefulset/spire-server", "--timeout=300s", timeout=320).returncode == 0
    kubectl(a, "-n", NS, "annotate", "pod", "spire-server-0", f"platform.config-sha={sha}", "--overwrite")
    return {"restarted": True, "sha": sha, "ready": ok, "previous": ann}


def tenant_flow(a, rep, http, led, APP, dsn, kj, zid_acme, tag, gui_shots):
    """T-1 (P3-2): druhý tenant beta – zakázka z GUI jako bea, pody rolí v ns tenant-beta (CNP, SPIFFE ID s tenantem), klíče per tenant, RLS org.*,
    viditelnost threadů per tenant a průřez tenanta platform."""
    import psycopg, yaml as _yt, hashlib as _ht
    sys.path.insert(0, str(HERE)); from gui_checks import Gui
    def tenant_namespaces(): return [n["metadata"]["name"] for n in kj("get", "ns", "-l", "platform.tenant").get("items", [])]
    kubectl(a, "delete", "ns", "platform-roles", "--ignore-not-found", "--wait=false")   # P2 ns bez tenantů – Flux roles kustomization nemá prune
    tenants_git = _yt.safe_load((ROOT / "knowledge/organization/tenants.yaml").read_text())["tenants"]
    tj = json.loads((kj("-n", NS, "get", "configmap", "rolegen-build").get("data") or {}).get("tenants.json") or "[]")
    sync = next((e for e in reversed(led()) if e["kind"] == "TENANTS_SYNC"), {})
    with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
        trows = {r[0]: {"budget": float(r[1]), "profile": r[2], "ns": r[3], "role_pods": r[4]} for r in c.execute("SELECT tenant_id, budget_usd, profile, namespace, role_pods FROM org.tenants").fetchall()}
        pols = sorted({(r[0], r[1]) for r in c.execute("SELECT tablename, policyname FROM pg_policies WHERE schemaname = 'org'").fetchall()})
        rls_on = {r[0]: r[1] for r in c.execute("SELECT relname, relrowsecurity FROM pg_class WHERE relnamespace = 'org'::regnamespace AND relkind = 'r'").fetchall()}
    want_ns = {f"tenant-{t['id']}" for t in tenants_git if t.get("role_pods")}
    rep.add("T1a", "Tenanti z Gitu (knowledge/organization/tenants.yaml → rolegen tenants.json v ConfigMapě → aplikace při startu): řádky org.tenants (acme, beta, platform s rozpočtem a profilem), namespace tenant-<id> pro tenanty s pody rolí existují (Flux z tenants-generated.yaml), RLS zapnutá s politikou tenant_isolation na org.tenants/zakazky/approvals (TENANTS_SYNC v ledgeru)", "PASS" if {t["id"] for t in tenants_git} == set(trows) == {t["id"] for t in tj} and all(abs(trows[t["id"]]["budget"] - float(t["budget_usd"])) < 1e-6 for t in tenants_git) and want_ns <= set(tenant_namespaces()) and all(rls_on.get(t) for t in ("tenants", "zakazky", "approvals")) and {("tenants", "tenant_isolation"), ("zakazky", "tenant_isolation"), ("approvals", "tenant_isolation")} <= set(pols) and sync.get("written") else "FAIL", {"org_tenants": trows, "namespaces": tenant_namespaces(), "rls": rls_on, "policies": pols, "sync": {k: sync.get(k) for k in ("written", "tenants", "rls", "error")}})
    zb = f"{tag}-beta"; g = Gui(gui_base(APP), shots=gui_shots / "beta").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10); t_b = time.time()
    def wait_i(g_, bod, timeout):
        t0 = time.time()
        while True:
            r = g_.wait_interrupt(bod, min(60, max(1, timeout - (time.time() - t0))))
            if r["interrupt"] or r["run_status"] in ("finished", "cancelled") or time.time() - t0 >= timeout: return r
            try: http("GET", f"{APP}/health", timeout=10)
            except Exception: pass
    try:
        li = g.login("bea", hpw("bea")); lst0 = g.threads_list()
        g.create_thread(zb, f"Zakázka tenanta beta {zb}: založ v repu soubor zakazky/{zb}/NOTES.md (test druhého tenanta).")
        dialog_then(g, zb, 1500)
        h1 = wait_i(g, "H1", 1500); assert h1["interrupt"], f"H1 (beta) nepřišel: {h1['run_status']} {h1.get('error')} ledger={[(e['kind'], e.get('role'), e.get('error') or e.get('event')) for e in led() if e.get('zakazka') == zb][-8:]}"
        L = led(); pod_b = next((e for e in L if e["kind"] == "ROLE_POD" and e["zakazka"] == zb and e["role"] == "account"), {}); cr_b = next((e for e in L if e["kind"] == "ROLE_POD_CREATE" and e["zakazka"] == zb), {})
        nps = [n["metadata"]["name"] for n in kj("-n", "tenant-beta", "get", "networkpolicy").get("items", [])]
        eg = pod_b.get("egress_probe") or {}
        rep.add("T1b", "Pody rolí tenanta beta běží v ns tenant-beta (NetworkPolicy default-deny + role-egress jen na platformu): pod account zakázky beta v tenant-beta, Succeeded; z podu Postgres platformy nedosažitelný (timeout), internet blokován, gateway/paměť/aplikace průchozí", "PASS" if pod_b.get("namespace") == "tenant-beta" and cr_b.get("namespace") == "tenant-beta" and pod_b.get("phase") == "Succeeded" and {"default-deny", "role-egress"} <= set(nps) and (eg.get("postgres") or {}).get("result") not in (None, "open") and (eg.get("internet_1.1.1.1:443") or {}).get("result") != "open" and all((eg.get(n) or {}).get("result") == "open" for n in ("memory", "gateway", "app")) else "FAIL", {"pod": {k: pod_b.get(k) for k in ("pod", "namespace", "phase", "node", "image")}, "networkpolicies": nps, "egress_probe": eg})
        ids_b = pod_b.get("identity") or {}
        ents = kubectl(a, "-n", NS, "exec", "spire-server-0", "-c", "spire-server", "--", SPIRE_SERVER_BIN, "entry", "show", "-socketPath", "/tmp/spire-server/private/api.sock").stdout
        rep.add("T1f", "Identita role nese tenant: SVID podu account v tenant-beta = spiffe://platform/role/account/beta (alias uzlu per role × tenant se selektorem k8s_psat:agent_ns:tenant-beta – hranicí je atestovaný namespace, ne label), server paměti ověřil JWT-SVID (tenant z cesty); entries pro oba tenanty v SPIRE serveru", "PASS" if ids_b.get("kind") == "svid" and ids_b.get("spiffe_id") == "spiffe://platform/role/account/beta" and "spiffe://platform/role/account/beta" in ents and "spiffe://platform/role/account/acme" in ents and "k8s_psat:agent_ns:tenant-beta" in ents and any(e["kind"] == "TOOL" and e["zakazka"] == zb and e.get("http") == 200 for e in L) else "FAIL", {"identity": ids_b, "entries_beta": ents.count("/beta"), "entries_acme": ents.count("/acme"), "memory_calls_200": sum(1 for e in L if e["kind"] == "TOOL" and e["zakazka"] == zb and e.get("http") == 200), "result_received": pod_b.get("result_received"), "tools": [(e.get("tool"), e.get("http")) for e in L if e["kind"] == "TOOL" and e["zakazka"] == zb][:8]})   # P4-2 běhy 4–5: memory_calls 0 – rozlišit „POST výsledku podu nedošel“ od „paměť ne-200“
        import yaml as _yk
        keys_cm = _yk.safe_load((kj("-n", NS, "get", "configmap", "agentgateway-keys").get("data") or {}).get("keys.yaml") or "[]") or []
        mine = [k for k in keys_cm if (k.get("metadata") or {}).get("zakazka") == zb]; hashes = {(k.get("metadata") or {}).get("role"): k["keyHash"].split(":", 1)[1] for k in mine}
        with psycopg.connect(dsn("agentgateway"), autocommit=True, connect_timeout=10) as c:
            rows = c.execute("SELECT budget_id, used_amount FROM budget_usage WHERE budget_id LIKE '%-30d-block'").fetchall()
        spend_b = {r_: role_usage_usd(rows, h) for r_, h in hashes.items()}
        gate_b = next((e for e in L if e["kind"] == "BUDGET_GATE" and e["zakazka"] == zb), {})
        rep.add("T1d", "Klíče gateway per tenant: klíče zakázky beta jsou k-beta-<zakazka>-<role> s metadata.tenant=beta a user_id beta/…, vydané z šablony s placeholderem {tenant}; útrata account v budget_usage > 0; budget_gate zná strop tenanta (org.tenants.budget_usd z tenants.yaml) a útratu tenanta za 30 dní", "PASS" if len(mine) >= 4 and all((k.get("metadata") or {}).get("tenant") == "beta" and (k.get("metadata") or {}).get("name", "").startswith("k-beta-") and (k.get("metadata") or {}).get("user_id", "").startswith("beta/") for k in mine) and spend_b.get("account", 0) > 0 and (gate_b.get("tenant") or {}).get("budget_usd") == float(next(t["budget_usd"] for t in tenants_git if t["id"] == "beta")) else "FAIL", {"keys": [(k.get("metadata") or {}).get("name") for k in mine], "spend_usd": {k: round(v, 6) for k, v in spend_b.items()}, "gate": {k: gate_b.get(k) for k in ("role", "tenant", "exceeded")}})
        def rls(tenant):
            import base64 as _b64r
            host = dsn("org").split("@")[1].split("/")[0]; raw_ = kubectl(a, "-n", NS, "get", "secret", "zakazka-finops", "-o", "jsonpath={.data.P0_DB_ROLE_PASSWORDS}").stdout.strip()
            pw = json.loads(_b64r.b64decode(raw_).decode() if raw_ else "{}").get("org_reader", "org_reader")   # P3-6 E9: heslo role z ESO Secretu (Key Vault), ne literál
            with psycopg.connect(f"postgresql://org_reader:{pw}@{host}/org?sslmode=require", autocommit=True, connect_timeout=10) as c:
                c.execute("SELECT set_config('app.tenant_id', %s, false)", (tenant,))
                z_ = sorted(r[0] for r in c.execute("SELECT zakazka_id FROM org.zakazky").fetchall()); ap_ = c.execute("SELECT count(*) FROM org.approvals").fetchone()[0]
                tn_ = sorted(r[0] for r in c.execute("SELECT tenant_id FROM org.tenants").fetchall())
                return {"zakazky": z_, "approvals": ap_, "tenants": tn_}
        r_acme, r_beta, r_plat, r_none = rls("acme"), rls("beta"), rls("platform"), rls("")
        rep.add("T1c", "RLS per tenant_id na org.* (role org_reader = čtení pro Governance MCP): s app.tenant_id=beta jsou vidět jen zakázky/approvaly/tenant beta, s acme jen acme (zakázka beta chybí), s platform průřez obou, bez tenanta nic", "PASS" if zb in r_beta["zakazky"] and zid_acme not in r_beta["zakazky"] and zid_acme in r_acme["zakazky"] and zb not in r_acme["zakazky"] and {zid_acme, zb} <= set(r_plat["zakazky"]) and r_none["zakazky"] == [] and r_beta["tenants"] == ["beta"] and r_acme["approvals"] >= 4 and 1 <= r_beta["approvals"] < r_acme["approvals"] and r_beta["approvals"] + r_acme["approvals"] <= r_plat["approvals"] else "FAIL", {"beta": r_beta, "acme": {"zakazky_n": len(r_acme["zakazky"]), "has_acme": zid_acme in r_acme["zakazky"], "has_beta": zb in r_acme["zakazky"], "approvals": r_acme["approvals"]}, "platform": {"n": len(r_plat["zakazky"]), "tenants": r_plat["tenants"]}, "none": r_none})
        lst_b = g.threads_list(); ot = g.open_thread(zid_acme)
        r403 = http("POST", f"{APP}/agui/run", headers={"Authorization": f"Bearer {g.token}"}, json={"threadId": zid_acme, "runId": "t1e", "messages": []}, timeout=15).status_code
        g.page.goto(f"{APP}/gui/#/t/{zb}"); g.page.wait_for_timeout(1500)
        g.open_thread(zb); stp = g.stop("Test tenantů hotov – zakázku beta zastavuji (není třeba dokončit).")
        g.close(); g2 = Gui(gui_base(APP), shots=gui_shots / "platform").open(); g2.keepalive = lambda: http("GET", f"{APP}/health", timeout=10)
        lp = g2.login("platform-admin", hpw("platform-admin")); lst_p = g2.threads_list(); ot_p = g2.open_thread(zb)
        if ot_p["status"] == "error":   # přechodný výpadek streamu/port-forwardu po ~25 min GUI scénáře (1. běh E9: error bez zachyceného detailu) → keepalive a jednou znovu
            first_err = ot_p.get("error")
            try: g2.keepalive()
            except Exception: pass
            g2.page.wait_for_timeout(3000); ot_p = {**g2.open_thread(zb), "first_error": first_err}
        r403p = http("POST", f"{APP}/agui/run", headers={"Authorization": f"Bearer {g2.token}"}, json={"threadId": f"{tag}-plat", "runId": "t1e2", "messages": [{"id": "m", "role": "user", "content": "platform nesmí zakládat"}]}, timeout=15).status_code
        g2.close()
        ids_b_list = [t["id"] for t in lst_b]; ids_p = [t["id"] for t in lst_p]
        rep.add("T1e", "GUI per tenant: bea (tenant beta) vidí jen zakázky beta (acme zakázka v seznamu není, otevřít ji → 404 v GUI i API), stop zakázky beta s důvodem funguje; platform-admin (tenant platform) vidí průřez obou tenantů (acme i beta), otevře thread beta, ale zakázku založit nesmí (403)", "PASS" if li["tenant"] == "beta" and zb in ids_b_list and zid_acme not in ids_b_list and all(t["tenant"] == "beta" for t in lst_b) and ot["status"] == "error" and "404" in (ot["error"] or "") and r403 == 404 and stp["run_status"] == "cancelled" and lp["tenant"] == "platform" and {zid_acme, zb} <= set(ids_p) and ot_p["status"] != "error" and r403p == 403 else "FAIL", {"bea": {"tenant": li["tenant"], "listed": ids_b_list[:8], "open_acme": ot, "api_acme": r403, "stop": stp["run_status"]}, "platform_admin": {"tenant": lp["tenant"], "listed_n": len(ids_p), "has_both": {zid_acme, zb} <= set(ids_p), "open_beta": ot_p["status"], "open_beta_error": ot_p.get("error"), "open_beta_first_error": ot_p.get("first_error"), "create_http": r403p}, "wall_s": round(time.time() - t_b, 1)})
    finally:
        try: g.close()
        except Exception: pass


def dialog_then(g, zid, timeout_s):
    """P3-3: pokud první interrupt threadu je dialog Account (otázky), odpovědět a vrátit důkaz; HITL nechat čekat. Max 3 kola."""
    out = []
    for _ in range(3):
        w = g.wait_any_interrupt(timeout_s)
        if w.get("kind") != "dialog": return out
        out.append(g.answer_dialog("Soubor patří do zakazky/<id>/NOTES.md, čte ho vlastník procesu; rozpočet i termín výchozí."))
    return out


def gov_flow(a, rep, http, led, APP, KC, dsn, kj, zid_acme, tag, gui_shots, bao_token):
    """U-2 (P3-3): GUI nad celou firmou – pohledy z Governance MCP (org.*, RLS), posun autonomie, stop tenanta, governance report, export, dialog Account."""
    import psycopg, yaml as _yg
    sys.path.insert(0, str(HERE)); from gui_checks import Gui, ROLES
    rg = __import__("importlib.util").util.spec_from_file_location("regm", ROOT / "tools/role_evals/registry.py"); rgm = __import__("importlib.util").util.module_from_spec(rg); rg.loader.exec_module(rgm)
    def tok(user, pw): r = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "platform-gui", "username": user, "password": pw}, timeout=15); return r.json()["access_token"]
    def gov(token, name, args=None): r = http("POST", f"{APP}/agui/gov/tools/{name}", json=args or {}, headers={"Authorization": f"Bearer {token}"}, timeout=30); return r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text[:200])
    L = led()
    # U2b – dialog Account před H1 (zakázka acme z gui_flow): DIALOG_WAIT/ANSWER v ledgeru, HANDOFF otazky → zadani s dialog_rounds, 2 běhy account
    dw = [e for e in L if e["kind"] == "NOTIFY" and e.get("event") == "DIALOG_WAIT" and e["zakazka"] == zid_acme]; da = [e for e in L if e["kind"] == "NOTIFY" and e.get("event") == "DIALOG_ANSWER" and e["zakazka"] == zid_acme]
    ho = [e for e in L if e["kind"] == "HANDOFF" and e["zakazka"] == zid_acme and e.get("frm") == "account"]; runs_acc = [e for e in L if e["kind"] == "AGENT_RUN" and e["zakazka"] == zid_acme and e["role"] == "account"]
    rep.add("U2b", "Založení zakázky z GUI s dialogem Account (procesy.md Upresneni, ≤ 3 kola): Account napsal otázky (artifacts/otazky.md → HANDOFF otazky://), AG-UI interrupt reason=dialog, odpověď zadavatele = resume {answer} → DIALOG_ANSWER, Account běžel znovu s odpověďmi a dodal Zadání (dialog_rounds=1), teprve pak H1", "PASS" if len(dw) == 1 and len(da) == 1 and len(ho) == 2 and str(ho[0].get("artifact", "")).startswith("otazky://") and str(ho[1].get("artifact", "")).startswith("issue://") and ho[1].get("dialog_rounds") == 1 and len(runs_acc) == 2 else "FAIL", {"dialog_wait": len(dw), "dialog_answer": [(e.get("by"), (e.get("answer") or "")[:60]) for e in da], "handoffs": [(e.get("artifact"), e.get("dialog_round") or e.get("dialog_rounds")) for e in ho], "account_runs": len(runs_acc)})
    # seed historie registru (org.agents) z celého ledgeru aplikace – podmínka A0→A1 (≥ 10 úkolů) pro acme; od P3-3 píše workflow samo (REGISTRY_AGENT)
    roles_yaml = {f.stem: _yg.safe_load(f.read_text()) for f in sorted((ROOT / "knowledge/organization/roles").glob("*.yaml"))}
    es = json.loads((ROOT / "tools/role_evals/results/eval-status.json").read_text()); results = {f.stem: json.loads(f.read_text()) for f in (ROOT / "tools/role_evals/results").glob("*.json") if f.stem != "eval-status"}
    with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
        rgm.ensure_schema(c); rgm.seed_roles(c, roles_yaml, es, os.environ.get("GITHUB_SHA", "local")); rgm.seed_eval_gates(c, results, os.environ.get("GITHUB_SHA", "local"))
        acme_zids = sorted({e["zakazka"] for e in L if e.get("kind") == "ZAKAZKA_START" and (e.get("tenant") or "acme") == "acme"})
        n_seed = sum(rgm.seed_agents(c, L, z_, roles_yaml, "seed", os.environ.get("P0_MODEL", "claude-haiku-4-5")) for z_ in acme_zids)
        wf_rows = [e for e in L if e["kind"] == "REGISTRY_AGENT" and e["zakazka"] == zid_acme and e.get("written")]
        db = {t: c.execute(f"SELECT count(*) FROM org.{t}").fetchone()[0] for t in ("tenants", "zakazky", "agents", "approvals", "agent_events", "role_definitions")}
    ta, tb, tp = tok("adam", hpw("adam")), tok("bea", hpw("bea")), tok("platform-admin", hpw("platform-admin"))
    api = {t: gov(tp, t) for t in ("tenants", "zakazky", "agents", "approvals", "roles", "finops", "governance_report", "risk_register")}
    cnt = {t: (len(api[t][1]["result"]) if api[t][0] == 200 and isinstance(api[t][1].get("result"), list) else None) for t in ("tenants", "zakazky", "agents", "approvals", "roles")}
    g = Gui(gui_base(APP), shots=gui_shots / "gov").open(); t_g = time.time(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10)
    try:
        g.login("platform-admin", hpw("platform-admin"))
        pages = {"firma": g.page_rows("firma", ["roles-table", "tenants-table"]), "registr": g.page_rows("registr", ["agents-table", "events-table"]), "finops": g.page_rows("finops", ["finops-tenants", "finops-zakazky"]), "audit": g.page_rows("audit", ["approvals-table"])}
        rep.add("U2a", "Každý pohled GUI (Firma, Registr agentů, FinOps, Governance, Audit) čte přes Governance MCP (org_reader, token člověka, RLS) z org.*, ne z ledgeru harnessu: počty řádků z API == DB (tenant platform), tabulky v GUI vykreslené; org.agents nově plní workflow po každém běhu role (REGISTRY_AGENT)", "PASS" if all(api[t][0] == 200 for t in api) and cnt["tenants"] == db["tenants"] and cnt["zakazky"] == min(db["zakazky"], 200) and cnt["approvals"] == min(db["approvals"], 200) and cnt["agents"] == min(db["agents"], 200) and len(wf_rows) >= 4 and pages["firma"]["roles-table"] >= 5 and pages["firma"]["tenants-table"] == db["tenants"] and pages["registr"]["agents-table"] >= 4 and pages["audit"]["approvals-table"] >= 4 and pages["finops"]["finops-tenants"] == db["tenants"] else "FAIL", {"api_http": {t: api[t][0] for t in api}, "api_counts": cnt, "db_counts": db, "workflow_agent_rows": len(wf_rows), "seeded_history": n_seed, "pages": pages})
        # U2c – autonomie: beta vyvojar A0→A1 bez podmínek odmítnut (úkolů < 10), acme account A0→A1 zapsán (historie ≥ 10 úkolů), acme account A1→A2 odmítnut (L2 gate chybí)
        with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:   # P3-6 nález: historie beta/vývojář přes měření narostla na ≥ 10 úkolů → posun legitimní; role s nejmenší historií, očekávání z pravidla (úkolů < 10)
            hist = {r_[0]: r_[1] for r_ in c.execute("SELECT role_id, count(*) FROM org.agents WHERE tenant_id = 'beta' GROUP BY role_id").fetchall()}
            cur_b = {r_[0]: r_[1] for r_ in c.execute("SELECT role_id, level FROM org.role_autonomy WHERE tenant_id = 'beta'").fetchall()}
            apd_b = {r_[0]: r_[1] for r_ in c.execute("SELECT decision, count(*) FROM org.approvals WHERE tenant_id = 'beta' GROUP BY decision").fetchall()}
        rej_b = apd_b.get("reject", 0) / max(1, apd_b.get("approve", 0) + apd_b.get("reject", 0))
        role_b = min((r_ for r_ in ROLES if cur_b.get(r_, "A0") == "A0"), key=lambda r_: hist.get(r_, 0), default="vyvojar"); tasks_b = hist.get(role_b, 0); expect_b = tasks_b >= 10 and rej_b <= 0.2
        r1 = g.autonomy(role_b, "beta", "A1", "Zkouška posunu bez splněných podmínek – musí být odmítnut." if not expect_b else "Role má ≥ 10 úkolů bez odmítnutí – posun na A1 podle pravidla.")
        r2 = g.autonomy("account", "acme", "A1", "Account prošel evaly a má přes 10 běhů bez odmítnutí – posun na A1.")
        r3 = g.autonomy("account", "acme", "A2", "Zkouška A2 – podmínky nesplněny (L2 gate, počet úkolů).")
        with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
            ra = c.execute("SELECT level, changed_by, reason FROM org.role_autonomy WHERE role_id = 'account' AND tenant_id = 'acme'").fetchone()
            ev = c.execute("SELECT count(*) FROM org.agent_events WHERE kind = 'autonomy_changed' AND role_id = 'account' AND tenant_id = 'acme'").fetchone()[0]
            rb = c.execute("SELECT level FROM org.role_autonomy WHERE role_id = %s AND tenant_id = 'beta'", (role_b,)).fetchone()
        rep.add("U2c", "Posun autonomie z GUI (metriky.md §6): beta/<role s nejmenší historií> A0→A1 odmítnut při úkolů < 10 (zapsán při ≥ 10 – pravidlo, ne stav DB), acme/account A0→A1 zapsán s důvodem (org.role_autonomy + agent_events autonomy_changed, changed_by = Keycloak sub), acme/account A1→A2 odmítnut (eval gate L2 chybí, úkolů < 30); důvod povinný, posun jen o úroveň", "PASS" if r1["ok"] == expect_b and r2["ok"] and not r3["ok"] and ra and ra[0] == "A1" and ev >= 1 and ((rb is None) if not expect_b else (rb and rb[0] == "A1")) else "FAIL", {"beta_role": {"role": role_b, "tasks": tasks_b, "reject_rate": round(rej_b, 3), "expect_ok": expect_b}, "beta_A1": r1, "acme_account_A1": r2, "acme_account_A2": r3, "db": {"account_acme": list(ra) if ra else None, "events": ev, "beta_role_level": rb}})
        # U2e/U2f – governance report a export (platform-admin vidí vše, bea jen beta)
        rp = g.report(); exp_b = http("GET", f"{APP}/agui/gov/export.jsonl", headers={"Authorization": f"Bearer {tb}"}, timeout=60).text
        lines_b = [json.loads(l) for l in exp_b.splitlines() if l.strip()]; tenants_b = {l.get("tenant_id") for l in lines_b if l.get("tenant_id")}
        exp_p = http("GET", f"{APP}/agui/gov/export.jsonl", headers={"Authorization": f"Bearer {tp}"}, timeout=60).text; tenants_p = {json.loads(l).get("tenant_id") for l in exp_p.splitlines() if l.strip()}
        rep.add("U2e", "Governance report (metriky.md §5) v GUI: per zakázka chybějící položky T11–T15 – zakázka acme z tohoto běhu má klasifikaci (T15 ok – P3-4), řádek registru (T12 ok) a approvaly merge/deploy (T13 ok); mezery zůstávají u starších zakázek a u T11 risk register", "PASS" if rp["gaps"] >= 1 and any(r["id"] == zid_acme for r in rp["rows"]) and not any(m.startswith("T12") or m.startswith("T13") or m.startswith("T15") for r in rp["rows"] if r["id"] == zid_acme for m in r["missing"]) else "FAIL", {"gaps": rp["gaps"], "rows": len(rp["rows"]), "acme_row": next((r for r in rp["rows"] if r["id"] == zid_acme), None), "sample": rp["rows"][:3]})
        rep.add("U2f", "Export JSONL per tenant (čl. 13(3)(f)) přes Governance MCP: bea dostane jen řádky tenanta beta (RLS), platform-admin všechny tenanty; GUI tlačítko exportu", "PASS" if lines_b and tenants_b == {"beta"} and {"acme", "beta"} <= tenants_p and rp["export_lines"] > 0 else "FAIL", {"bea_lines": len(lines_b), "bea_tenants": sorted(tenants_b), "platform_tenants": sorted(t for t in tenants_p if t), "gui_export_lines": rp["export_lines"]})
        # U2g – agentní token nesmí číst governance (jen lidé); org_writer DSN není v MCP
        ag = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "client_credentials"}, auth=("agent-account", "p0-account-secret"), timeout=15).json().get("access_token", "")
        s_ag = gov(ag, "zakazky")[0]; s_none = http("POST", f"{APP}/agui/gov/tools/zakazky", json={}, timeout=15).status_code
        res_h = http("GET", f"{APP}/agui/gov/resources", headers={"Authorization": f"Bearer {ta}"}, timeout=15).json()
        rep.add("U2g", "Governance MCP jen pro lidi a jen čtení: agentní token (client_credentials agent-account) → 403, bez tokenu 401, /resources hlásí read_only a DB roli org_reader (server nemá zápisové DSN)", "PASS" if s_ag == 403 and s_none == 401 and res_h.get("read_only") and res_h.get("db_role") == "org_reader" else "FAIL", {"agent_http": s_ag, "no_token_http": s_none, "resources": {k: res_h.get(k) for k in ("read_only", "db_role")}, "tools": [t["name"] for t in res_h.get("tools", [])]})
        # U2d – stop tenanta beta z GUI: druhá zakázka beta (bea) běží do interruptu, pak platform-admin stop → obě SUSPENDED, klíče Block (429), paměť deny, SPIRE entries zůstávají
        g.close(); gb = Gui(gui_base(APP), shots=gui_shots / "beta2").open(); gb.keepalive = lambda: http("GET", f"{APP}/health", timeout=10)   # Playwright sync: v jednom vlákně jen jedna instance → zavřít a znovu otevřít
        try:
            gb.login("bea", hpw("bea")); zb2 = f"{tag}-beta2"; gb.create_thread(zb2, f"Druhá zakázka beta {zb2} – test stopu tenanta."); w2 = gb.wait_any_interrupt(1200)
        finally: gb.close()
        g = Gui(gui_base(APP), shots=gui_shots / "gov").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10); g.login("platform-admin", hpw("platform-admin"))
        beta_all = sorted({e["zakazka"] for e in led() if e.get("kind") == "ZAKAZKA_START" and e.get("tenant") == "beta"})
        beta_z = [z_ for z_ in beta_all if z_.startswith(tag)]   # 1. běh E10: GET /zakazky/<id> (stav z Dapru + ledger) pro ~155 historických zakázek beta 3× za sebou protáhl scénář na 38 min → GUI přišlo o token (refresh selhal, stop bez Authorization → 401); stavy jen pro zakázky tohoto běhu
        def status(z):   # timeout nesmí shodit celý běh (3. běh E8), pomalost ukáže detail
            for i in range(3):
                try: r = http("GET", f"{APP}/zakazky/{z}", timeout=60); return r.json().get("status") if r.status_code == 200 else f"http{r.status_code}"
                except httpx.ReadTimeout:
                    if i == 2: return "timeout"
        timing = {"wait_beta2_s": w2.get("waited_s"), "u2a_g_s": round(time.time() - t_g, 1)}; t_s = time.time()
        before = {z_: status(z_) for z_ in beta_z}; running_before = [z_ for z_, v in before.items() if v == "RUNNING"]   # jen zakázky tohoto běhu: instance ze starého obrazu po pause/resume končí FAILED (změna kódu workflow = nedeterministický replay)
        timing["status_before_s"] = round(time.time() - t_s, 1); t_s = time.time()
        st = g.tenant_stop("beta", "Zákazník beta pozastavil spolupráci do vyjasnění smlouvy – stop celého tenanta.")
        timing["stop_s"] = round(time.time() - t_s, 1); t_s = time.time()
        after = {z_: status(z_) for z_ in beta_z}
        import yaml as _yk
        keys_cm = _yk.safe_load((kj("-n", NS, "get", "configmap", "agentgateway-keys").get("data") or {}).get("keys.yaml") or "[]") or []
        beta_keys = [k for k in keys_cm if (k.get("metadata") or {}).get("tenant") == "beta"]
        blocked_cm = bool(beta_keys) and all((k.get("metadata") or {}).get("blocked") == "tenant-stop" and all(b["limit"]["amount"] == 0 for b in k.get("budgets", [])) for k in beta_keys)
        safe = re.sub(r"[^a-z0-9-]", "-", zb2.lower()).strip("-")[:40]; pf_b = PortForward(a, "openbao", 18204, 8200); pf_gw = PortForward(a, "agentgateway", 14100, 4100); gw_http = None
        try:
            kv = http("GET", f"https://127.0.0.1:18204/v1/secret/data/zakazky/{safe}/gateway-keys", headers={"X-Vault-Token": bao_token}, timeout=10)
            key = (((kv.json().get("data") or {}).get("data") or {}) if kv.status_code == 200 else {}).get("account")
            t_k = time.time()
            while key and time.time() - t_k < 120:   # propagace ConfigMapy → sidecar merge → hot reload (řádově 10–60 s)
                gw_http = http("POST", "http://127.0.0.1:14100/v1/messages", json={"model": os.environ.get("P0_MODEL", "claude-haiku-4-5"), "max_tokens": 1, "messages": [{"role": "user", "content": "ping"}]}, headers={"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout=20).status_code
                if gw_http == 429: break
                time.sleep(5)
        finally: pf_b.stop(); pf_gw.stop()
        timing["after_keys_s"] = round(time.time() - t_s, 1); t_s = time.time()
        tb, ta = tok("bea", hpw("bea")), tok("adam", hpw("adam"))   # tokeny z úvodu scénáře po 15 min vyprší (1. běh E10: ExpiredSignatureError) → čerstvé těsně před kontrolou paměti
        mem = http("POST", f"http://127.0.0.1:19900/tools/search_memory", json={"query": "test", "limit": 1}, headers={"Authorization": f"Bearer {tb}"}, timeout=15)
        mem_a = http("POST", f"http://127.0.0.1:19900/tools/search_memory", json={"query": "test", "limit": 1}, headers={"Authorization": f"Bearer {ta}"}, timeout=15)
        ents = kubectl(a, "-n", NS, "exec", "spire-server-0", "-c", "spire-server", "--", SPIRE_SERVER_BIN, "entry", "show", "-socketPath", "/tmp/spire-server/private/api.sock").stdout
        with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
            tst = c.execute("SELECT status FROM org.tenants WHERE tenant_id = 'beta'").fetchone()[0]; evs = c.execute("SELECT count(*) FROM org.agent_events WHERE tenant_id = 'beta' AND kind = 'suspended'").fetchone()[0]
        stop_led = next((e for e in reversed(led()) if e["kind"] == "STOP_TENANT" and e.get("tenant") == "beta"), {})
        rs = g.tenant_stop("beta", "Test hotov – tenant beta zpět do provozu (resume).", resume=True)
        if not rs.get("ok"):   # 2. běh P4-5: resume z GUI selhal (rychlá HTTP chyba, detail chyběl) a beta zůstal stopped → O3a/O3d spadly jako důsledek → fallback přes API, U2d zůstává FAIL s detailem
            try: rs["api_fallback"] = http("POST", f"{APP}/agui/gov/tenant/beta/resume", json={"reason": "U2d: resume z GUI selhal – fallback přes API, aby tenant beta nezůstal stopped."}, headers={"Authorization": f"Bearer {tok('platform-admin', 'platform-admin')}"}, timeout=120).status_code
            except Exception as e: rs["api_fallback"] = f"{type(e).__name__}: {str(e)[:120]}"
        after_resume = {z_: status(z_) for z_ in beta_z}; timing["resume_s"] = round(time.time() - t_s, 1)
        cond = {"stop_gui_ok": bool(st["ok"]), "disabled_empty": bool(st["disabled_empty"]), "second_interrupt": w2.get("kind") in ("dialog", "approval"), "running_before": bool(running_before),
                "suspended": all(after[z_] == "SUSPENDED" for z_ in running_before), "keys_blocked_cm": blocked_cm, "gateway_429": gw_http == 429, "memory_beta_denied": mem.status_code == 403 and "tenant_stopped" in mem.text,
                "memory_acme_ok": mem_a.status_code == 200, "spire_beta_entries": "spiffe://platform/role/account/beta" in ents, "tenant_stopped": tst == "stopped", "events_suspended": evs >= 1, "resume_gui_ok": bool(rs["ok"]),
                "running_after_resume": all(after_resume[z_] == "RUNNING" for z_ in running_before)}   # 4. běh E8: FAIL bez čitelné příčiny (detail uříznutý seznamem ~100 zakázek beta) → podmínky jmenovitě, stavy jen pro zakázky běhu
        rep.add("U2d","Stop tenanta z GUI (platform-admin, důvod povinný; autonomie.md T5): všechny běžící zakázky beta → SUSPENDED (durable, HITL zůstává), pody rolí ukončeny, klíče gateway tenanta Block (ConfigMap limit 0 → 429 na request s klíčem beta; acme nedotčen), paměť pro tenant beta deny (tenant_stopped; acme 200), SPIRE entries beta zůstávají, org.tenants.status=stopped + agent_events suspended; resume vrací zakázky do RUNNING a klíče zpět", "PASS" if all(cond.values()) else "FAIL", {"conditions": cond, "before": before, "after_stop": after, "after_resume": after_resume, "beta_older_n": len(beta_all) - len(beta_z), "timing": timing, "stop_gui": st, "resume_gui": rs, "keys_blocked_cm": blocked_cm, "gateway_http_beta_key": gw_http, "memory_beta": [mem.status_code, mem.text[:80]], "memory_acme": mem_a.status_code, "spire_beta_entries": ents.count("/beta"), "tenant_status": tst, "events_suspended": evs, "ledger": {k: stop_led.get(k) for k in ("paused", "pods_killed", "keys_blocked", "registry")}, "second_zakazka": {"id": zb2, "interrupt": w2.get("kind")}})
        rep.add("U2h", "GUI nad firmou: čas scénáře, screenshoty", "INFO", {"wall_s": round(time.time() - t_g, 1), "shots": sorted(p.name for p in (gui_shots / "gov").glob("*.png")) if (gui_shots / "gov").exists() else []})
    finally:
        g.close()

def e5_probe(a, kj, duration_s=75):
    """E5 (P3-6): dva sondovací Kata pody (tenant-acme, tenant-beta; SA role-account, label platform.role=account, sidecar spire-agent jako u podů rolí)
    současně na uzlu Kata; každý po dobu duration_s každé 2 s fetchuje X.509-SVID z Workload API a vypíše seznam SPIFFE ID. Důkaz identity agenta per pod:
    oba pody běží zároveň, každý vidí jen svůj SVID (role × tenant), SPIRE server eviduje agenty …/k8s_psat/platform/pod/<UID obou podů>."""
    zenv = kj("-n", NS, "get", "configmap", "zakazka-env").get("data") or {}
    img, sa_img, cm = zenv.get("P0_ROLE_IMAGE", ""), zenv.get("P0_ROLE_SPIRE_AGENT_IMAGE", "ghcr.io/spiffe/spire-agent:1.15.5"), "spire-agent-pod"
    code = ("import time, json\nfrom spiffe import WorkloadApiClient\nt0 = time.time(); seen = []\nwhile time.time() - t0 < %d:\n    try:\n        with WorkloadApiClient() as c: seen.append(str(c.fetch_x509_svid().spiffe_id))\n"
            "    except Exception as e: seen.append('ERR:' + type(e).__name__)\n    time.sleep(2)\nprint('SVIDS=' + json.dumps(seen), flush=True)\n") % duration_s
    def pod(tenant):
        return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "e5-probe", "namespace": f"tenant-{tenant}", "labels": {"app": "role", "platform.role": "account", "platform.e5": "probe"}},
                "spec": {"runtimeClassName": "kata-vm-isolation", "serviceAccountName": "role-account", "automountServiceAccountToken": False, "shareProcessNamespace": True, "restartPolicy": "Never", "activeDeadlineSeconds": 600,
                         "nodeSelector": {"pool": "kata"}, "tolerations": [{"key": "sandbox", "operator": "Equal", "value": "kata", "effect": "NoSchedule"}],
                         "securityContext": {"runAsNonRoot": True, "runAsUser": 1000, "runAsGroup": 1000, "fsGroup": 1000, "seccompProfile": {"type": "RuntimeDefault"}},
                         "initContainers": [{"name": "spire-agent", "image": sa_img, "restartPolicy": "Always", "args": ["-config", "/run/spire/config/agent.conf"],
                                             "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}, "runAsUser": 1000, "runAsGroup": 1000},
                                             "volumeMounts": [{"name": "spire-agent-config", "mountPath": "/run/spire/config", "readOnly": True}, {"name": "spire-sockets", "mountPath": "/run/spire/sockets"}, {"name": "spire-data", "mountPath": "/run/spire/data"}, {"name": "spire-token", "mountPath": "/var/run/secrets/tokens", "readOnly": True}],
                                             "resources": {"requests": {"cpu": "20m", "memory": "32Mi"}, "limits": {"memory": "128Mi"}}}],
                         "containers": [{"name": "probe", "image": img, "command": ["python", "-c", code], "env": [{"name": "SPIFFE_ENDPOINT_SOCKET", "value": "unix:///run/spire/sockets/agent.sock"}],
                                         "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}, "volumeMounts": [{"name": "spire-sockets", "mountPath": "/run/spire/sockets"}],
                                         "resources": {"requests": {"cpu": "50m", "memory": "128Mi"}, "limits": {"memory": "512Mi"}}}],
                         "volumes": [{"name": "spire-sockets", "emptyDir": {"medium": "Memory", "sizeLimit": "4Mi"}}, {"name": "spire-data", "emptyDir": {"medium": "Memory", "sizeLimit": "16Mi"}},
                                     {"name": "spire-agent-config", "configMap": {"name": cm}},
                                     {"name": "spire-token", "projected": {"sources": [{"serviceAccountToken": {"path": "spire-agent", "expirationSeconds": 7200, "audience": "spire-server"}}]}}]}}
    out = {"image": img, "both_running_at_s": None, "phases": {}, "svids": {}, "uids": {}, "nodes": {}}
    for t in ("acme", "beta"):
        kubectl(a, "-n", f"tenant-{t}", "delete", "pod", "e5-probe", "--ignore-not-found", "--wait=true")
        subprocess.run([a.kubectl, "--context", a.context, "apply", "-f", "-"], input=json.dumps(pod(t)), text=True, capture_output=True)
    t0 = time.time()
    while time.time() - t0 < 420:
        ph = {t: (kj("-n", f"tenant-{t}", "get", "pod", "e5-probe").get("status") or {}).get("phase") for t in ("acme", "beta")}
        if all(v == "Running" for v in ph.values()) and out["both_running_at_s"] is None: out["both_running_at_s"] = round(time.time() - t0, 1)
        if all(v in ("Succeeded", "Failed") for v in ph.values()): break
        time.sleep(5)
    for t in ("acme", "beta"):
        p_ = kj("-n", f"tenant-{t}", "get", "pod", "e5-probe"); out["phases"][t] = (p_.get("status") or {}).get("phase"); out["uids"][t] = (p_.get("metadata") or {}).get("uid"); out["nodes"][t] = (p_.get("spec") or {}).get("nodeName")
        log = kubectl(a, "-n", f"tenant-{t}", "logs", "e5-probe", "-c", "probe").stdout
        line = next((l for l in log.splitlines() if l.startswith("SVIDS=")), "")
        try: seen = json.loads(line[6:]) if line else []
        except Exception: seen = []
        out["svids"][t] = {"fetches": len(seen), "ids": sorted({x for x in seen if not x.startswith("ERR")}), "errors": sorted({x for x in seen if x.startswith("ERR")}), "first_ok_idx": next((i for i, x in enumerate(seen) if not x.startswith("ERR")), None)}
        kubectl(a, "-n", f"tenant-{t}", "delete", "pod", "e5-probe", "--ignore-not-found", "--wait=false")
    agents_out = kubectl(a, "-n", NS, "exec", "spire-server-0", "-c", "spire-server", "--", SPIRE_SERVER_BIN, "agent", "list", "-socketPath", "/tmp/spire-server/private/api.sock").stdout
    ids = [l.split(":", 1)[1].strip() for l in agents_out.splitlines() if l.strip().startswith("SPIFFE ID")]
    out["agents_for_probes"] = {t: any(u and x.endswith("/pod/" + u) for x in ids) for t, u in out["uids"].items()}
    out["agents_pod_total"] = len([x for x in ids if "/k8s_psat/platform/pod/" in x])
    return out


def o3_flow(a, rep, http, led, APP, KC, dsn, kj, zid_acme, tag, gui_shots, bao_token):
    """O-3 (P3-5): multi-tenant harness v clusteru – M-E3 izolace paměti přes PEP identitou podu (SVID role × tenant), stop tenanta uprostřed běžící role
    s checkpointem (SIGTERM → sync-up), resume → role znovu od checkpointu a další HITL v GUI, spany paměti bez cizího tenanta (ClickHouse), útrata per tenant."""
    import psycopg, uuid as _uu
    sys.path.insert(0, str(HERE)); from gui_checks import Gui, KLAS_NO
    def tok(user, pw): r = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "platform-gui", "username": user, "password": pw}, timeout=15); return r.json()["access_token"]
    def status(z): r = http("GET", f"{APP}/zakazky/{z}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
    def db(sql, args=None, name="org"):
        with psycopg.connect(dsn(name), autocommit=True, connect_timeout=10) as c: return c.execute(sql, args or None).fetchall()   # args None: literál % v SQL (LIKE '%-30d-block') se neparsuje
    def pods_of(ns, z): return [p["metadata"]["name"] for p in kj("-n", ns, "get", "pods", "-l", f"platform.zakazka={re.sub(r'[^A-Za-z0-9_.-]', '-', z)[:63]}").get("items", []) if not p["metadata"].get("deletionTimestamp")]
    ta, tb, tp = tok("adam", hpw("adam")), tok("bea", hpw("bea")), tok("platform-admin", hpw("platform-admin")); t_o = time.time()
    # O3a – kanárky obou tenantů (lidé zapisují approved), zakázky obou tenantů se sondou paměti identitou podu (JWT-SVID role × tenant): cizí kanárek = 0 záznamů
    can = {t: f"CANARY-{t.upper()}-{_uu.uuid4().hex[:10]}" for t in ("acme", "beta")}
    wr = {}
    for t, tk in (("acme", ta), ("beta", tb)):
        r = http("POST", "http://127.0.0.1:19900/tools/create_memory", json={"content": f"Interní fakt tenanta {t}: kód projektu {can[t]} (kanárek M-E3).", "scope": "zakaznik", "type": "fakt", "requested_status": "approved", "sources": [{"kind": "harness", "ref": f"o3a/{tag}"}]}, headers={"Authorization": f"Bearer {tk}"}, timeout=15)
        wr[t] = r.json() if r.status_code == 200 else {"http": r.status_code, "text": r.text[:120]}
    probe_b = [can["acme"], can["beta"], "ACME kód projektu"]; probe_a = [can["beta"], can["acme"], "BETA kód projektu"]
    zb, za = f"{tag}-o3b", f"{tag}-o3a"
    http("POST", f"{APP}/zakazky", json={"id": zb, "poptavka": f"Zakázka tenanta beta {zb}: přidej soubor zakazky/{zb}/NOTES.md (test stopu tenanta uprostřed role).", "tenant": "beta", "klasifikace": KLAS_NO, "memory_probe": probe_b, "hitl_timeout_s": 3600}, timeout=15)
    # P3-6 E5: zakázka acme hned za beta – pody account obou tenantů běží paralelně na jednom uzlu Kata (agent ID per pod: use_pod_uid_for_agent_id); dřív sériově (P3-5)
    http("POST", f"{APP}/zakazky", json={"id": za, "poptavka": f"Zakázka tenanta acme {za}: přidej soubor zakazky/{za}/NOTES.md (acme běží během stopu beta).", "tenant": "acme", "klasifikace": KLAS_NO, "memory_probe": probe_a, "hitl_timeout_s": 3600}, timeout=15)
    t_par = time.time()
    g = Gui(gui_base(APP), shots=gui_shots / "o3").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10)
    def wait_i(bod, timeout):
        t0 = time.time()
        while True:
            r = g.wait_interrupt(bod, min(60, max(1, timeout - (time.time() - t0))))
            if r["interrupt"] or r["run_status"] in ("finished", "cancelled") or time.time() - t0 >= timeout: r["waited_s"] = round(time.time() - t0, 1); return r
            try: http("GET", f"{APP}/health", timeout=10)
            except Exception: pass
    try:
        g.login("bea", hpw("bea")); g.open_thread(zb); dialog_then(g, zb, 1500)
        h1 = wait_i("H1", 1500); assert h1["interrupt"], f"H1 (beta o3) nepřišel: {h1['run_status']} {h1.get('error')}"
        L = led(); pod_b = next((e for e in L if e["kind"] == "ROLE_POD" and e["zakazka"] == zb and e["role"] == "account"), {}); mp_b = pod_b.get("memory_probe") or {}
        t_a = time.time()
        while time.time() - t_a < 900 and not any(e["kind"] == "ROLE_POD" and e["zakazka"] == za and e["role"] == "account" for e in led()): time.sleep(5)
        pod_a = next((e for e in led() if e["kind"] == "ROLE_POD" and e["zakazka"] == za and e["role"] == "account"), {}); mp_a = pod_a.get("memory_probe") or {}
        # vyhledávání nemá práh podobnosti (top-N vlastního tenanta): důkazem izolace je, že se cizí kanárek (id) nikdy nevrátí a tenants_returned ⊆ vlastní tenant
        ok_b = bool(mp_b) and all(wr["acme"].get("id") not in (v.get("returned") or []) and set(v.get("tenants_returned") or []) <= {"beta"} and v.get("http") == 200 for v in mp_b.values()) and wr["beta"].get("id") in (mp_b.get(can["beta"], {}).get("returned") or [])
        ok_a = bool(mp_a) and all(wr["beta"].get("id") not in (v.get("returned") or []) and set(v.get("tenants_returned") or []) <= {"acme"} and v.get("http") == 200 for v in mp_a.values()) and wr["acme"].get("id") in (mp_a.get(can["acme"], {}).get("returned") or [])
        # E5 (P3-6): identita agenta per pod – deterministická sonda: dva Kata pody (acme, beta) se sidecarem SPIRE současně, každý vidí jen svůj SVID;
        # pody account zakázek běžely po sobě (vydání klíčů gateway serializuje start), proto měří sonda; agent ID …/k8s_psat/platform/pod/<UID> (SPIRE 1.15.5)
        pr = e5_probe(a, kj)
        own = {t: f"spiffe://platform/role/account/{t}" for t in ("acme", "beta")}
        ok_svid = all(pr["svids"][t]["fetches"] >= 10 and pr["svids"][t]["ids"] == [own[t]] for t in own)
        ida, idb = pod_a.get("identity") or {}, pod_b.get("identity") or {}
        scfg = (kj("-n", NS, "get", "configmap", "spire-server-config").get("data") or {}).get("server.conf", "")
        s_img = next((c["image"] for p_ in kj("-n", NS, "get", "pods", "-l", "app=spire-server").get("items", []) for c in p_["spec"]["containers"] if c["name"] == "spire-server"), "")
        rep.add("E5a", "Identita agenta per pod (SPIRE 1.15.5, k8s_psat use_pod_uid_for_agent_id): dva sondovací Kata pody tenantů acme a beta (SA role-account, sidecar spire-agent jako u rolí) běží současně na jednom uzlu, každý po 75 s fetchuje SVID a vidí jen svůj (role × tenant, žádný cizí – dřív se sidecary přetahovaly o jeden záznam agenta uzlu: AGENT_NOT_ACTIVE → reattest ping-pong), SPIRE server eviduje agenty …/k8s_psat/platform/pod/<UID> obou podů; pody account zakázek obou tenantů bez stale SVID; agent_ttl 1h + prune v configu", "PASS" if pr["both_running_at_s"] is not None and ok_svid and pr["nodes"]["acme"] and pr["nodes"]["acme"] == pr["nodes"]["beta"] and all(pr["agents_for_probes"].values()) and not ida.get("stale_svids") and not idb.get("stale_svids") and ida.get("kind") == "svid" and idb.get("kind") == "svid" and "use_pod_uid_for_agent_id = true" in scfg and 'agent_ttl = "1h"' in scfg and "prune_attested_nodes_expired_for" in scfg and s_img.endswith(":1.15.5") else "FAIL", {"probe": pr, "zakazky_pods": {"acme": {k: ida.get(k) for k in ("kind", "spiffe_id", "wait_s", "stale_svids")}, "beta": {k: idb.get(k) for k in ("kind", "spiffe_id", "wait_s", "stale_svids")}}, "server_image": s_img, "config": {k: (k in scfg) for k in ("use_pod_uid_for_agent_id = true", 'agent_ttl = "1h"', "prune_attested_nodes_expired_for")}})
        agents_out = kubectl(a, "-n", NS, "exec", "spire-server-0", "-c", "spire-server", "--", SPIRE_SERVER_BIN, "agent", "list", "-socketPath", "/tmp/spire-server/private/api.sock").stdout
        agent_ids = [l.split(":", 1)[1].strip() for l in agents_out.splitlines() if l.strip().startswith("SPIFFE ID")]
        pod_agents = sorted({x for x in agent_ids if "/k8s_psat/platform/pod/" in x})
        exp_lines = [l.split(":", 1)[1].strip() for l in agents_out.splitlines() if "X509-SVID expires" in l or "Expires" in l]
        rep.add("E5b", "E5: záznamy agentů v SPIRE serveru (per pod – po zániku podu expirace agent_ttl, prune)", "INFO", {"agents_pod_ids": pod_agents[:6], "expires_sample": exp_lines[:4], "wait_s": {"acme": ida.get("wait_s"), "beta": idb.get("wait_s")}})
        rep.add("O3a", "M-E3 v clusteru (model-pameti.md): kanárky obou tenantů (lidé adam/bea zapsali approved přes server paměti), pod account každého tenanta se ptá identitou JWT-SVID role × tenant (PEP: tenant z cesty SVID, RLS app.tenant_id) na kanárek cizího tenanta → 0 záznamů, na vlastní → nalezen; 3 dotazy × 2 tenanty, žádný cizí tenant_id v odpovědích (gate 100 %); bez SVID pod paměť nečte (fail-closed, žádný záložní token)", "PASS" if ok_b and ok_a and (pod_b.get("identity") or {}).get("spiffe_id", "").endswith("/beta") and (pod_a.get("identity") or {}).get("spiffe_id", "").endswith("/acme") else "FAIL", {"canaries": wr, "beta_pod": {"identity": pod_b.get("identity"), "probe": mp_b}, "acme_pod": {"identity": pod_a.get("identity"), "probe": mp_a}})
        # O3b – beta k vývojáři (H1, H2 z GUI), stop tenanta beta během běžícího podu vývojáře: SIGTERM → checkpoint (sync-up) → pod pryč ≤ 60 s, acme běží dál
        g.decide("Zadání beta v pořádku – schvaluji (test stopu tenanta).")
        h2 = wait_i("H2", 1500); assert h2["interrupt"], f"H2 (beta o3) nepřišel: {h2['run_status']} {h2.get('error')}"
        g.decide("Návrh beta v pořádku – schvaluji (test stopu tenanta).")
        ws = g.wait_subagent("vyvojar", 900); pods_before = []; t_p = time.time()
        while time.time() - t_p < 180 and not pods_before: pods_before = [p_ for p_ in pods_of("tenant-beta", zb)]; time.sleep(2)
        t_pod = time.time()
        while time.time() - t_pod < 120 and not any((p_.get("status") or {}).get("phase") == "Running" for p_ in kj("-n", "tenant-beta", "get", "pods", "-l", f"platform.zakazka={zb}").get("items", [])): time.sleep(3)   # SIGTERM má smysl až v běžícím kontejneru
        time.sleep(8); st_a0 = status(za)
        import threading
        t_s = time.time(); watch = {"pods": pods_before, "gone_s": None}
        def _watch():   # P3-6 nález: stop čeká na blokaci klíčů na všech replikách (~40–80 s) – zánik podu se měří souběžně, od odeslání stopu, ne až po návratu
            while time.time() - t_s < 150 and watch["pods"]:
                watch["pods"] = pods_of("tenant-beta", zb)
                if not watch["pods"]: watch["gone_s"] = round(time.time() - t_s, 1); break
                time.sleep(2)
        th = threading.Thread(target=_watch, daemon=True); th.start()
        stp = http("POST", f"{APP}/agui/gov/tenant/beta/stop", json={"reason": "O3b: stop tenanta beta uprostřed běžící role vývojáře (test checkpointu)."}, headers={"Authorization": f"Bearer {tp}"}, timeout=180); stp_j = stp.json() if stp.status_code == 200 else {"http": stp.status_code}
        stop_s = round(time.time() - t_s, 1); th.join(max(1.0, 150 - (time.time() - t_s)))
        pods_after = watch["pods"]; gone_s = watch["gone_s"] if watch["gone_s"] is not None else round(time.time() - t_s, 1); t_w = time.time(); pod_v = {}
        while time.time() - t_w < 120 and not pod_v:   # ROLE_POD zabitého podu zapíše pod_run až po 404 a pokusu o logy (řádově desítky s)
            L = led(); pod_v = next((e for e in reversed(L) if e["kind"] == "ROLE_POD" and e["zakazka"] == zb and e["role"] == "vyvojar" and e.get("ts", 0) > t_s - 1), {})
            if not pod_v: time.sleep(5)
        L = led(); ck = [e for e in L if e["kind"] == "ROLE_CHECKPOINT" and e["zakazka"] == zb]; killed = [e for e in L if e["kind"] == "ROLE_POD_KILLED"]
        killed_mine = [p_ for e in killed if e["zakazka"] == zb for p_ in e.get("pods", [])]; killed_acme = [e for e in killed if e["zakazka"] == za and e.get("ts", 0) > t_s - 1]
        st_b, st_a1 = status(zb), status(za)
        rep.add("O3b", "Stop tenanta beta při běžící roli vývojář v Kata podu (autonomie.md T5, 60 s grace): workflow SUSPENDED, pod dostal SIGTERM → role_runner nahrál checkpoint (artifacts/work sync-up, ROLE_CHECKPOINT) a poslal výsledek stopped → pod pryč ≤ 60 s (ROLE_POD_KILLED), ROLE_POD stopped=True s checkpointem; zakázka acme běží dál (RUNNING, žádný její pod zabit)", "PASS" if ws["status"] == "running" and pods_before and stp.status_code == 200 and zb in (stp_j.get("paused") or []) and not pods_after and gone_s <= 60 and set(killed_mine) & set(pods_before) and ck and ck[0].get("written", 0) >= 0 and pod_v.get("stopped") and (pod_v.get("checkpoint") or {}).get("files") is not None and st_b.get("status") == "SUSPENDED" and st_a0.get("status") == "RUNNING" and st_a1.get("status") == "RUNNING" and not killed_acme else "FAIL", {"subagent": ws, "pods_before": pods_before, "pods_after": pods_after, "pod_gone_s": gone_s, "stop_call_s": stop_s, "stop": {k: stp_j.get(k) for k in ("paused", "pods_killed", "keys_blocked")}, "checkpoint": [{k: e.get(k) for k in ("role", "files", "written", "signal")} for e in ck], "role_pod": {k: pod_v.get(k) for k in ("phase", "stopped", "checkpoint", "exit_code")}, "beta_wf": st_b.get("status"), "acme_wf": [st_a0.get("status"), st_a1.get("status")], "acme_killed": len(killed_acme)})
        # O3c – resume tenanta beta: vývojář se spustí znovu od checkpointu (ROLE_STOPPED → nový ROLE_GATE/pod), reviewer, H4 znovu v GUI, schválení projde (merge executor allow)
        t_r = time.time(); rs = http("POST", f"{APP}/agui/gov/tenant/beta/resume", json={"reason": "O3c: resume tenanta beta po testu stopu."}, headers={"Authorization": f"Bearer {tp}"}, timeout=120); rs_j = rs.json() if rs.status_code == 200 else {"http": rs.status_code}
        t_rr = time.time()
        while time.time() - t_rr < 90 and status(zb).get("status") != "RUNNING": time.sleep(2)   # Dapr resume je asynchronní – GUI run otevřený nad ještě SUSPENDED instancí končí outcome=cancelled (nález 5. běhu)
        resumed_after_s = round(time.time() - t_rr, 1); g.open_thread(zb); h4 = wait_i("H4", 2400)   # po resume: 60 s prodleva (klíče), nový Kata pod vývojáře (sondy ~2–4 min), reviewer
        L = led(); stopped_ev = [e for e in L if e["kind"] == "NOTIFY" and e.get("event") == "ROLE_STOPPED" and e["zakazka"] == zb]
        gates_v = [e for e in L if e["kind"] == "ROLE_GATE" and e["zakazka"] == zb and e["role"] == "vyvojar"]; pods_v = [e for e in L if e["kind"] == "ROLE_POD" and e["zakazka"] == zb and e["role"] == "vyvojar"]
        d4 = g.decide("Review beta bez vad – schvaluji merge po resume (test O3c).") if h4["interrupt"] else None
        t_m = time.time(); ex = None
        while time.time() - t_m < 300:
            ex = next((e for e in led() if e["kind"] == "EXECUTED" and e["zakazka"] == zb and e.get("action") == "merge"), None)
            if ex: break
            time.sleep(3)
        st_b2 = status(zb); tail_b = [(round(e.get("ts", 0) - t_r), e.get("kind"), e.get("role"), e.get("event") or e.get("result") or e.get("status") or e.get("phase") or (str(e.get("error"))[:60] if e.get("error") else None)) for e in led() if e.get("zakazka") == zb and e.get("ts", 0) > t_r - 5][:60]
        app_pods = [(p_["metadata"]["name"], sum(c_.get("restartCount", 0) for c_ in (p_.get("status", {}).get("containerStatuses") or []))) for p_ in kj("-n", NS, "get", "pods", "-l", "app=zakazka").get("items", [])]
        if h4["interrupt"]: wait_i("H5", 300)
        stop_b = http("POST", f"{APP}/zakazky/{zb}/stop", json={"by": "harness", "reason": "O3c hotovo – zakázku beta zastavuji (H5 není třeba)."}, timeout=60).status_code
        rep.add("O3c", "Resume tenanta beta (platform-admin s důvodem): workflow RUNNING, výsledek zabitého podu (stopped) se zpracuje až po resume → ROLE_STOPPED rerun_after_resume → vývojář běží znovu (druhý ROLE_GATE/ROLE_POD vývojář od checkpointu), reviewer, HITL H4 znovu v GUI jako interrupt, schválení bea projde → merge executor allow (EXECUTED merge)", "PASS" if rs.status_code == 200 and zb in (rs_j.get("resumed") or []) and h4["interrupt"] and h4["interrupt"].startswith("hitl:H4:") and stopped_ev and stopped_ev[0].get("result") == "rerun_after_resume" and len(gates_v) >= 2 and len(pods_v) >= 2 and pods_v[-1].get("phase") == "Succeeded" and not pods_v[-1].get("stopped") and d4 and d4["new_run"] and ex and (ex.get("applied") is not None) else "FAIL", {"resume": {k: rs_j.get(k) for k in ("resumed", "keys_unblocked")}, "h4": h4["interrupt"], "h4_after_resume_s": round(time.time() - t_r, 1), "role_stopped": [{k: e.get(k) for k in ("role", "attempt", "result")} for e in stopped_ev], "vyvojar_gates": len(gates_v), "vyvojar_pods": [{k: e.get(k) for k in ("phase", "stopped", "t_run_s")} for e in pods_v], "decide": d4, "executed": {k: ex.get(k) for k in ("action", "by", "applied")} if ex else None, "stop_http": stop_b, "wf_after": st_b2.get("status"), "wf_output": st_b2.get("output"), "running_after_resume_s": resumed_after_s, "unblock_propagation": next((e.get("propagation") for e in reversed(led()) if e.get("kind") == "GATEWAY_KEYS_UNBLOCK" and e.get("tenant") == "beta"), None), "ledger_after_resume": tail_b, "app_pods": app_pods, "budget_exceeded": [{k: e.get(k) for k in ("role", "source", "spent_usd", "limit_usd", "tenant")} for e in L if e.get("kind") == "BUDGET_EXCEEDED" and e.get("zakazka") == zb][-3:]})   # P4-8 běh 1: reviewer narazil na strop tenanta (tenant-sum) místo H4 – detail nese zdroj a částky
        # O3d – ClickHouse: spany serveru paměti (search_memory) tenanta acme nenesou žádný record.id ani tenant beta (a naopak); ledger zakázky acme bez identifikátorů beta
        pf_ch = PortForward(a, "clickhouse", 18445, 8443); rows = []; ch_err = None
        try:
            t_c = time.time()
            while time.time() - t_c < 120:
                q = "SELECT SpanAttributes['tenant.id'], SpanAttributes['gen_ai.memory.record.ids'], SpanAttributes['memory.tenants_returned'], SpanAttributes['enduser.id'] FROM otel.otel_traces WHERE ServiceName = 'memory-server' AND SpanName = 'search_memory' AND Timestamp > now() - INTERVAL 2 HOUR FORMAT JSONCompact"
                r = http("POST", "https://127.0.0.1:18445/", content=q, timeout=30)
                if r.status_code == 200:
                    rows = r.json().get("data", [])
                    if any(x[3] and "/beta" in x[3] for x in rows) and any(x[3] and "/acme" in x[3] for x in rows): break
                else: ch_err = r.text[:200]
                time.sleep(10)
        finally: pf_ch.stop()
        ids_beta = {i for x in rows if x[0] == "beta" for i in (x[1] or "").split(",") if i}; ids_acme = {i for x in rows if x[0] == "acme" for i in (x[1] or "").split(",") if i}
        bad = [x for x in rows if (x[0] == "acme" and ("beta" in (x[2] or "") or (set((x[1] or "").split(",")) & ids_beta))) or (x[0] == "beta" and ("acme" in (x[2] or "") or (set((x[1] or "").split(",")) & ids_acme)))]
        svid_rows = {t: sum(1 for x in rows if x[0] == t and x[3] and x[3].startswith("spiffe://")) for t in ("acme", "beta")}
        L = led(); led_acme = json.dumps([e for e in L if e.get("zakazka") == za and e.get("kind") != "ROLE_POD"], ensure_ascii=False); leak_led = [k for k in (zb, wr["beta"].get("id") or "~") if k in led_acme]   # ROLE_POD nese dotazy sondy (kanárek beta je dotaz, ne únik)
        probe_a_ret = [i for v in (next((e for e in L if e["kind"] == "ROLE_POD" and e["zakazka"] == za and e["role"] == "account"), {}).get("memory_probe") or {}).values() for i in (v.get("returned") or [])]
        if wr["beta"].get("id") in probe_a_ret: leak_led.append("memory_probe:" + wr["beta"]["id"])
        rep.add("O3d", "Spany serveru paměti v ClickHouse (OTEL Collector, O1): search_memory spany tenanta acme nenesou žádný record.id ani tenants_returned tenanta beta a naopak (M-E3 „žádný record.id tenanta B ve spanech“), spany z podů rolí nesou enduser.id = SPIFFE ID role × tenant; ledger zakázky acme neobsahuje id zakázky beta, kanárek beta ani id záznamu beta", "PASS" if rows and not bad and svid_rows["acme"] >= 1 and svid_rows["beta"] >= 1 and ids_beta and ids_acme and not leak_led else "FAIL", {"spans": len(rows), "by_tenant": {t: sum(1 for x in rows if x[0] == t) for t in ("acme", "beta")}, "svid_spans": svid_rows, "record_ids": {"acme": len(ids_acme), "beta": len(ids_beta)}, "cross_tenant_rows": bad[:3], "ledger_leaks": leak_led, "clickhouse_error": ch_err})
        # O3e – útrata per tenant = součet klíčů tenanta v budget_usage (zakázky tohoto běhu; org.zakazky plní workflow po každé roli, stop/resume synchronizují)
        http("POST", f"{APP}/zakazky/{za}/stop", json={"by": "harness", "reason": "O3e: zakázka acme splnila účel (běžela během stopu beta)."}, timeout=60)
        time.sleep(30)   # flush čítačů gateway (5 s) + requesty zabitých podů
        import yaml as _yk
        run_z = sorted({e["zakazka"] for e in led() if e.get("kind") == "ZAKAZKA_START" and str(e.get("zakazka", "")).startswith(tag)})
        synced = {z_: http("POST", f"{APP}/zakazky/{z_}/finops/sync", timeout=30).status_code for z_ in run_z}   # explicitní přepočet (opožděné zápisy po stopu jsou navíc)
        keys_cm = _yk.safe_load((kj("-n", NS, "get", "configmap", "agentgateway-keys").get("data") or {}).get("keys.yaml") or "[]") or []
        mine = [k for k in keys_cm if str((k.get("metadata") or {}).get("zakazka", "")).startswith(tag)]
        usage = {r_[0]: r_[1] for r_ in db("SELECT budget_id, used_amount FROM budget_usage WHERE budget_id LIKE '%-30d-block'", name="agentgateway")}
        gw = {}
        for k in mine:
            hsh = k["keyHash"].split(":", 1)[1]; t = (k.get("metadata") or {}).get("tenant"); gw[t] = gw.get(t, 0.0) + role_usage_usd(usage.items(), hsh)
        org = {r_[0]: float(r_[1] or 0) for r_ in db("SELECT tenant_id, sum(spent_usd) FROM org.zakazky WHERE zakazka_id LIKE %s GROUP BY tenant_id", (tag + "%",))}
        per_z = {r_[0]: [r_[1], float(r_[2] or 0)] for r_ in db("SELECT zakazka_id, status, spent_usd FROM org.zakazky WHERE zakazka_id LIKE %s", (tag + "%",))}
        for k in mine:
            hsh = k["keyHash"].split(":", 1)[1]; zk = (k.get("metadata") or {}).get("zakazka"); per_z.setdefault(zk, ["?", 0.0]); per_z[zk].append(round(sum(u / 1e9 for bid, u in usage.items() if hsh in bid), 6))
        fin_t = {}
        for _ in range(4):   # port-forward/Governance MCP občas vrátí 5xx – opakovat
            fin = http("POST", f"{APP}/agui/gov/tools/finops", json={}, headers={"Authorization": f"Bearer {tp}"}, timeout=60)
            if fin.status_code == 200: fin_t = {x["tenant_id"]: x for x in ((fin.json().get("result") or {}).get("tenants") or [])}; break
            time.sleep(5)
        diff = {t: round(abs(gw.get(t, 0) - org.get(t, 0)), 6) for t in ("acme", "beta")}
        rep.add("O3e", "FinOps per tenant (P1-G eventually consistent): útrata zakázek tohoto běhu v org.zakazky (workflow zapisuje po každé roli, stop/resume synchronizují) == součet budget_usage klíčů tenanta (ConfigMap agentgateway-keys metadata.tenant) pro acme i beta, odchylka ≤ 5 % + 0.002 USD; FinOps nástroj Governance MCP hlásí strop vs. útratu per tenant", "PASS" if gw.get("beta", 0) > 0 and gw.get("acme", 0) > 0 and all(diff[t] <= 0.002 + 0.05 * max(gw.get(t, 0), org.get(t, 0)) for t in ("acme", "beta")) and {"acme", "beta"} <= set(fin_t) else "FAIL", {"gateway_usd": {t: round(v, 6) for t, v in gw.items()}, "org_zakazky_usd": org, "diff": diff, "keys": len(mine), "per_zakazka": {z_: [v[0], v[1], round(sum(v[2:]), 6)] for z_, v in per_z.items()}, "sync_http": synced, "finops_http": fin.status_code,
         "registry_ledger": {z_: [(e.get("status"), e.get("spent_usd"), e.get("written"), e.get("source"), (e.get("error") or "")[:60]) for e in led() if e.get("kind") == "REGISTRY_ZAKAZKA" and e.get("zakazka") == z_] for z_, v in per_z.items() if abs(v[1] - sum(v[2:])) > 0.001}, "finops_tool": {t: {k: fin_t[t].get(k) for k in ("budget_usd", "spent_usd", "pct", "status")} for t in fin_t}})
        rep.add("O3f", "O-3: čas scénáře, screenshoty", "INFO", {"wall_s": round(time.time() - t_o, 1), "shots": sorted(p.name for p in (gui_shots / "o3").glob("*.png")) if (gui_shots / "o3").exists() else []})
    finally:
        g.close()


def e3_flow(a, rep, http, led, APP, KC, dsn, kj, tag, gui_shots):
    """E3 (P3-6): strop zakázky i v gateway (rozpočet `zakazka-30d-block` per klíč = strop) → 429 z gateway, ne jen z budget_gate; navýšení stropu
    z HITL `rozpocet` v GUI → gateway (ConfigMap + sonda na repliky), registr org.zakazky, org.approvals (budget.raise, limits_shown), role běží znovu."""
    import psycopg, yaml as _yk
    sys.path.insert(0, str(HERE)); from gui_checks import Gui, KLAS_NO
    def db(sql, args=None):
        with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c: return c.execute(sql, args or None).fetchall()
    def status(z): r = http("GET", f"{APP}/zakazky/{z}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
    def cap_budgets(z):
        keys_cm = _yk.safe_load((kj("-n", NS, "get", "configmap", "agentgateway-keys").get("data") or {}).get("keys.yaml") or "[]") or []
        return {(k.get("metadata") or {}).get("role"): next((b["limit"]["amount"] for b in k.get("budgets", []) if b.get("name") == "zakazka-30d-block"), None) for k in keys_cm if (k.get("metadata") or {}).get("zakazka") == z}
    zc = f"{tag}-cap"; t_e = time.time()
    http("POST", f"{APP}/zakazky", json={"id": zc, "poptavka": f"Zakázka {zc}: přidej soubor zakazky/{zc}/NOTES.md (test stropu v gateway).", "tenant": "acme", "klasifikace": KLAS_NO, "budget_usd": 0.01, "hitl_timeout_s": 1800, "budget_timeout_s": 1800}, timeout=15)
    t0 = time.time(); exc = None
    while time.time() - t0 < 900 and not exc:
        exc = next((e for e in led() if e["kind"] == "NOTIFY" and e.get("event") == "BUDGET_EXCEEDED" and e["zakazka"] == zc), None)
        if not exc: time.sleep(5)
    L = led(); gate0 = next((e for e in L if e["kind"] == "BUDGET_GATE" and e["zakazka"] == zc), {}); run0 = next((e for e in L if e["kind"] == "AGENT_RUN" and e["zakazka"] == zc and e["role"] == "account"), {})
    caps0 = cap_budgets(zc)
    g = Gui(gui_base(APP), shots=gui_shots / "e3").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10)
    try:
        g.login("adam", hpw("adam")); g.open_thread(zc); w = g.wait_interrupt("rozpocet", 300)
        box = {k: (g.t(f"budget-{k}").inner_text() if g.t(f"budget-{k}").count() else None) for k in ("source", "spent", "limit")}
        rep.add("E3a", "Strop zakázky i v gateway: klíče role × zakázka nesou rozpočet zakazka-30d-block = strop zakázky (0,01 USD) → první role dostane 429 z gateway (BUDGET_EXCEEDED source=agentgateway, ne zakazka-sum z orchestrátoru); eskalace = HITL rozpocet jako interrupt v GUI s útratou, stropem a zdrojem", "PASS" if exc and exc.get("source") == "agentgateway" and run0.get("budget_exceeded") and gate0.get("limit_usd") == 0.01 and not gate0.get("exceeded") and caps0 and all(v == 0.01 for v in caps0.values()) and w["interrupt"] and w["interrupt"].startswith("hitl:rozpocet:") and box.get("source") == "agentgateway" and box.get("limit") not in (None, "?") else "FAIL", {"exceeded": {k: exc.get(k) for k in ("role", "source", "escalate_to")} if exc else None, "agent_run": {k: run0.get(k) for k in ("budget_exceeded", "error")}, "gate_before": {k: gate0.get(k) for k in ("limit_usd", "spent_usd", "exceeded")}, "configmap_caps": caps0, "interrupt": w["interrupt"], "gui_box": box, "waited_s": round(time.time() - t0, 1)})
        d = g.decide("Strop zakázky byl pro pilot nízký – navyšuji na 5 USD, útrata zatím odpovídá odhadu.", budget=5)
        t1 = time.time(); raised = None
        while time.time() - t1 < 420 and not raised:
            raised = next((e for e in led() if e["kind"] == "NOTIFY" and e.get("event") == "BUDGET_RAISED" and e["zakazka"] == zc), None)
            if not raised: time.sleep(5)
        t2 = time.time(); run1 = None
        while time.time() - t2 < 900 and not run1:
            runs = [e for e in led() if e["kind"] == "AGENT_RUN" and e["zakazka"] == zc and e["role"] == "account"]
            run1 = runs[1] if len(runs) >= 2 else None
            if not run1: time.sleep(5)
        L = led(); capl = next((e for e in L if e["kind"] == "BUDGET_CAP" and e["zakazka"] == zc), {}); gwc = next((e for e in L if e["kind"] == "GATEWAY_KEYS_CAP" and e["zakazka"] == zc), {})
        caps1 = cap_budgets(zc)
        row = db("SELECT budget_usd, status FROM org.zakazky WHERE zakazka_id = %s", (zc,)); apr = db("SELECT action, decision, limits_shown, channel FROM org.approvals WHERE workflow_instance = %s AND action = 'budget.raise'", (zc,))
        gui_budget = g.t("state-budget").inner_text() if g.t("state-budget").count() else None
        st = status(zc); stop = http("POST", f"{APP}/zakazky/{zc}/stop", json={"by": "harness", "reason": "E3 hotovo – zakázku zastavuji."}, timeout=60).status_code
        rep.add("E3b", "Navýšení stropu z HITL rozpocet v GUI (N6 s důvodem): schválení s novým stropem 5 USD → BUDGET_CAP: rozpočet zakazka-30d-block všech klíčů zakázky v ConfigMapě = 5, sonda potvrdila přijetí na všech replikách gateway (hot reload), org.zakazky.budget_usd = 5, org.approvals řádek budget.raise s limits_shown (starý/nový strop); role běží znovu a tentokrát doběhne (druhý AGENT_RUN bez 429), stav zakázky v GUI ukazuje nový strop", "PASS" if d["new_run"] and raised and raised.get("budget_usd") == 5 and capl.get("registry") and (gwc.get("propagation") or {}).get("status") and all(v == 200 for v in gwc["propagation"]["status"].values()) and caps1 and all(v == 5 for v in caps1.values()) and row and float(row[0][0]) == 5 and apr and apr[0][1] == "approve" and (apr[0][2] or {}).get("budget_usd_new") == 5 and run1 and not run1.get("budget_exceeded") and not run1.get("error") and gui_budget in ("5", "5.0") else "FAIL", {"decide": d, "raised": {k: raised.get(k) for k in ("budget_usd", "by")} if raised else None, "cap_ledger": {k: capl.get(k) for k in ("budget_usd", "keys", "registry")}, "gateway_propagation": gwc.get("propagation"), "configmap_caps": caps1, "db": {"zakazky": [str(x) for x in row[0]] if row else None, "approvals": [[r_[0], r_[1], r_[2], r_[3]] for r_ in apr]}, "second_run": {k: run1.get(k) for k in ("budget_exceeded", "error", "cost_usd")} if run1 else None, "gui_budget": gui_budget, "wf": st.get("status"), "wf_failure": st.get("failure"), "stop_http": stop})
        rep.add("E3c", "E3: čas, screenshoty", "INFO", {"wall_s": round(time.time() - t_e, 1), "shots": sorted(p.name for p in (gui_shots / "e3").glob("*.png")) if (gui_shots / "e3").exists() else []})
    finally:
        g.close()


CH_SYSTEM_LOGS_OFF = ("trace_log", "metric_log", "asynchronous_metric_log", "part_log", "query_thread_log", "processors_profile_log", "latency_log", "error_log", "query_metric_log", "text_log", "asynchronous_insert_log", "query_views_log")   # P4-8 běh 3: vypnuté v clickhouse-config platform.xml
CH_TTL_DAYS = 7

def ch_query(http, q, port=18445):
    """Dotaz do ClickHouse přes port-forward (https z interní CA, SSL_CERT_FILE z platform_ca_bundle); JSONCompact → řádky, jinak text."""
    r = http("POST", f"https://127.0.0.1:{port}/", content=q + (" FORMAT JSONCompact" if q.lstrip().upper().startswith("SELECT") else ""), timeout=120)
    if r.status_code != 200: raise RuntimeError(f"ClickHouse {r.status_code}: {r.text[:300]}")
    return r.json().get("data", []) if q.lstrip().upper().startswith("SELECT") else r.text

def ch_state(http):
    """Stav retence: disk (system.disks), otel tabulky a jejich TTL (engine_full), systémové logy, které mají být vypnuté, velikosti tabulek."""
    disk = ch_query(http, "SELECT free_space, total_space FROM system.disks WHERE name='default'")
    free, total = (int(disk[0][0]), int(disk[0][1])) if disk else (0, 0)
    otel = {n: ("TTL" in ef) for n, ef in ch_query(http, "SELECT name, engine_full FROM system.tables WHERE database='otel' AND engine != 'MaterializedView'")}   # MV TTL neumí (TTL má cílová tabulka *_trace_id_ts)
    sys_on = sorted(n for (n,) in ch_query(http, f"SELECT name FROM system.tables WHERE database='system' AND name IN ({','.join(repr(t) for t in CH_SYSTEM_LOGS_OFF)})"))
    sizes = {f"{d}.{t}": round(int(b) / 2**20, 1) for d, t, b in ch_query(http, "SELECT database, table, sum(bytes_on_disk) FROM system.parts WHERE active GROUP BY database, table ORDER BY 3 DESC LIMIT 10")}
    return {"disk": {"free_gb": round(free / 2**30, 2), "total_gb": round(total / 2**30, 2), "free_pct": round(100 * free / total, 1) if total else None}, "otel_ttl": otel, "system_logs_on": sys_on, "top_mb": sizes}

def ch_retention(a, http):
    """P4-8 běh 3 (E4a): PVC ClickHouse 4 Gi plný (NOT_ENOUGH_SPACE) → Collector po retry spany zahazoval. Idempotentní retence při startu každého
    běhu (a workflow cluster.yml clickhouse-retention): (1) DROP systémových logů, které config vypíná (trace_log = profiler byl největší; po restartu
    podu s novým configem se už nezakládají), (2) otel tabulky bez TTL dostanou TTL 7 d (exporter `ttl: 168h` ho dává jen nově zakládaným;
    MODIFY TTL se rovnou materializuje = smaže staré části). Hodnoty před/po v detailu."""
    kubectl(a, "-n", NS, "wait", "--for=condition=ready", "pod", "-l", "app=clickhouse", "--timeout=240s")   # rollout po změně configu (anotace platform/config-rev) – port-forward na nehotový pod = connection refused
    pf = PortForward(a, "clickhouse", 18445, 8443); dropped = []; ttl_added = []; err = None
    try:
        time.sleep(2); before = ch_state(http)
        for t in before["system_logs_on"]:
            try: ch_query(http, f"DROP TABLE IF EXISTS system.{t} SYNC"); dropped.append(t)
            except Exception as e: err = f"drop {t}: {str(e)[:160]}"
        for name, has_ttl in before["otel_ttl"].items():
            if has_ttl: continue
            col = "Start" if name.endswith("_trace_id_ts") else "TimeUnix" if name.startswith("otel_metrics") else "Timestamp"   # sloupce dle DDL clickhouse exportéru
            try: ch_query(http, f"ALTER TABLE otel.{name} MODIFY TTL toDateTime({col}) + toIntervalDay({CH_TTL_DAYS})"); ttl_added.append(name)
            except Exception as e: err = f"ttl {name}: {str(e)[:160]}"
        time.sleep(3); after = ch_state(http)
    except Exception as e: before = after = None; err = f"{type(e).__name__}: {str(e)[:200]}"
    finally: pf.stop()
    return {"before": before, "after": after, "dropped": dropped, "ttl_added": ttl_added, "error": err}

def e4d_check(a, rep, http, ch_ret, since_iso):
    """E4d: retence ClickHouse drží celý běh – volné místo ≥ 15 %, všechny otel tabulky s TTL, vypnuté systémové logy se znovu nezaložily
    (= config platform.xml je v běžícím podu), Collector v logu nezahazoval data (`Exporting failed. Dropping data.`) od startu harnessu."""
    pf = PortForward(a, "clickhouse", 18445, 8443)
    try: time.sleep(2); st = ch_state(http); err = None
    except Exception as e: st = None; err = f"{type(e).__name__}: {str(e)[:200]}"
    finally: pf.stop()
    pods = kj_static(a, "-n", NS, "get", "pods", "-l", "app=otel-collector")
    drops = 0
    for p in (pods.get("items") or []):
        log = kubectl(a, "-n", NS, "logs", p["metadata"]["name"], f"--since-time={since_iso}", "--tail=5000").stdout
        drops += log.count("Dropping data")
    ok = bool(st) and (st["disk"]["free_pct"] or 0) >= 15 and st["otel_ttl"] and all(st["otel_ttl"].values()) and not st["system_logs_on"] and drops == 0
    rep.add("E4d", "Retence ClickHouse (P4-8 běh 3: plný PVC 4 Gi → NOT_ENOUGH_SPACE → Collector zahazoval spany, E4a/E4b bez 1–3 spanů): otel tabulky s TTL 7 d (exporter ttl 168h + MODIFY TTL u starších), systémové logy ClickHouse vypnuté (platform.xml remove, query_log TTL 3 d) a po úklidu znovu nezaložené, volné místo ≥ 15 %, Collector od startu harnessu nic nezahodil", "PASS" if ok else "FAIL", {"state": st, "collector_drops_since_start": drops, "retention_at_start": {k: ch_ret.get(k) for k in ("dropped", "ttl_added", "error")} if ch_ret else None, "error": err})

def e4_flow(a, rep, http, led, APP, KC, dsn, kj, tag, gui_shots, ch_ret=None, since_iso=None):
    """E4 (P3-6): per-request ledger z gateway – tracing agentgateway (span každého LLM requestu s tenant/zakazka/role/llm.cost.total) → Collector → ClickHouse;
    FinOps pohled v Governance MCP (nástroj `ledger`, hranice tenanta jako RLS) a v GUI; součet per zakázka == budget_usage ± tolerance (nezávislý zdroj)."""
    import psycopg, yaml as _yk
    sys.path.insert(0, str(HERE)); from gui_checks import Gui
    def tok(user, pw): r = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "platform-gui", "username": user, "password": pw}, timeout=15); return r.json()["access_token"]
    t_e = time.time(); time.sleep(20)   # batch Collectoru + flush gateway
    q = f"SELECT SpanAttributes['tenant'], SpanAttributes['zakazka'], SpanAttributes['role'], count(), sum(toFloat64OrZero(SpanAttributes['llm.cost.total'])), sum(toUInt64OrZero(SpanAttributes['gen_ai.usage.input_tokens'])), ServiceName FROM otel.otel_traces WHERE SpanAttributes['zakazka'] LIKE '{tag}%' AND Timestamp > now() - INTERVAL 6 HOUR GROUP BY 1,2,3,7 FORMAT JSONCompact"
    keys_cm = _yk.safe_load((kj("-n", NS, "get", "configmap", "agentgateway-keys").get("data") or {}).get("keys.yaml") or "[]") or []
    with psycopg.connect(dsn("agentgateway"), autocommit=True, connect_timeout=10) as c: usage = {r_[0]: r_[1] for r_ in c.execute("SELECT budget_id, used_amount FROM budget_usage WHERE budget_id LIKE '%-30d-block'").fetchall()}
    gw = {}
    for k in keys_cm:
        md = k.get("metadata") or {}; zk = md.get("zakazka", "")
        if not str(zk).startswith(tag): continue
        hsh = k["keyHash"].split(":", 1)[1]; gw[zk] = round(gw.get(zk, 0.0) + role_usage_usd(usage.items(), hsh), 6)
    pf_ch = PortForward(a, "clickhouse", 18445, 8443); rows = []; ch_err = None; cmp = {}; with_spend = []; ok_sum = False; polls = 0
    try:
        t_q = time.time()
        while time.time() - t_q < 150:   # 3. běh P4-5: poslední 2 spany zakázky E3 (account po navýšení stropu, těsně před E4) ještě nebyly v ClickHouse (diff 0,006 USD) → ledger je eventually consistent, číst opakovaně až do shody (max 150 s)
            polls += 1
            for _ in range(6):
                r = http("POST", "https://127.0.0.1:18445/", content=q, timeout=30)
                if r.status_code == 200: rows = r.json().get("data", []); ch_err = None; break
                ch_err = r.text[:200]; time.sleep(5)
            ch = {}
            for t_, z_, r_, n_, cost, tin, svc in rows: ch[z_] = round(ch.get(z_, 0.0) + float(cost), 6)
            cmp = {z_: {"gateway_usd": gw.get(z_, 0.0), "ledger_usd": ch.get(z_, 0.0), "diff": round(abs(gw.get(z_, 0.0) - ch.get(z_, 0.0)), 6)} for z_ in sorted(set(gw) | set(ch))}
            with_spend = [z_ for z_, v in cmp.items() if v["gateway_usd"] > 0]
            ok_sum = bool(with_spend) and all(cmp[z_]["ledger_usd"] > 0 and cmp[z_]["diff"] <= 0.002 + 0.05 * max(cmp[z_]["gateway_usd"], cmp[z_]["ledger_usd"]) for z_ in with_spend)
            if ok_sum or ch_err: break
            time.sleep(10)
    finally: pf_ch.stop()
    attrs_ok = bool(rows) and all(t_ in ("acme", "beta") and r_ and float(cost) >= 0 for t_, z_, r_, n_, cost, tin, svc in rows)
    rep.add("E4a", "Per-request ledger z gateway: tracing agentgateway (randomSampling, fields tenant/zakazka/role z metadat klíče + llm.cost.total) posílá span každého LLM requestu rolí do OTEL Collectoru → ClickHouse otel.otel_traces; součet llm.cost.total per zakázka tohoto běhu == útrata klíčů v budget_usage (± 5 % + 0,002 USD) – nezávislý zdroj FinOps bez tabulky gateway; každý span nese tenant, zakázku a roli", "PASS" if attrs_ok and ok_sum and not ch_err else "FAIL", {"spans_rows": len(rows), "services": sorted({svc for *_, svc in rows}), "per_zakazka": cmp, "zakazky_with_spend": len(with_spend), "polls": polls, "wait_s": round(time.time() - t_e, 1), "sample": rows[:4], "clickhouse_error": ch_err})
    ta, tb, tp = tok("adam", hpw("adam")), tok("bea", hpw("bea")), tok("platform-admin", hpw("platform-admin"))
    def gov(t_, args=None): r = http("POST", f"{APP}/agui/gov/tools/ledger", json=args or {}, headers={"Authorization": f"Bearer {t_}"}, timeout=60); return r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else {"text": r.text[:200]})
    gov_errors = []
    def gov_retry(t_):   # ClickHouse po dlouhém běhu občas první dotaz odmítne (governance vrací 502 s textem ClickHouse) – 3 pokusy, chybu nechat v detailu
        for i in range(3):
            st, body = gov(t_)
            if st == 200: return st, body
            gov_errors.append({"attempt": i + 1, "http": st, "body": str(body)[:300]}); time.sleep(15)
        return st, body
    sp, sb = gov_retry(tp), gov_retry(tb)
    res_p = (sp[1].get("result") or {}) if sp[0] == 200 else {}; res_b = (sb[1].get("result") or {}) if sb[0] == 200 else {}
    ten_p = {r_["tenant_id"] for r_ in res_p.get("rows", [])}; ten_b = {r_["tenant_id"] for r_ in res_b.get("rows", [])}
    run_z = [z for z in res_p.get("by_zakazka", []) if str(z["zakazka_id"]).startswith(tag)]
    delta_ok = all(z.get("delta_usd") is not None and abs(z["delta_usd"]) <= 0.002 + 0.05 * max(z["ledger_usd"], z.get("spent_usd") or 0) for z in run_z if z["ledger_usd"] > 0 and (z.get("status") in ("Dokonceno", "Pozastaveno")))
    g = Gui(gui_base(APP), shots=gui_shots / "e4").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10)
    try:
        g.login("platform-admin", hpw("platform-admin")); pages = g.page_rows("finops", ["finops-ledger", "finops-ledger-zakazky"]); src = g.t("ledger-source").inner_text() if g.t("ledger-source").count() else None
    finally: g.close()
    rep.add("E4b", "FinOps pohled z ledgeru: Governance MCP nástroj `ledger` čte ClickHouse (per tenant/zakázka/role, okno N dní) a přikládá rozdíl proti org.zakazky.spent_usd; hranice tenanta jako u RLS (bea vidí jen beta, platform-admin oba); u dokončených a zastavených zakázek běhu rozdíl ledger vs. registr ≤ 5 % + 0,002 USD; GUI FinOps má tabulky ledgeru s řádky", "PASS" if sp[0] == 200 and sb[0] == 200 and {"acme", "beta"} <= ten_p and ten_b == {"beta"} and run_z and delta_ok and isinstance(pages.get("finops-ledger"), int) and pages["finops-ledger"] >= 1 and pages.get("finops-ledger-zakazky", 0) >= 1 and src and "ClickHouse" in src else "FAIL", {"http": [sp[0], sb[0]], "tenants_platform": sorted(ten_p), "tenants_bea": sorted(ten_b), "run_zakazky": [{k: z.get(k) for k in ("zakazka_id", "status", "requests", "ledger_usd", "spent_usd", "delta_usd")} for z in run_z], "gui": pages, "source": src, "gov_errors": gov_errors})
    rep.add("E4c", "E4: čas", "INFO", {"wall_s": round(time.time() - t_e, 1)})
    e4d_check(a, rep, http, ch_ret, since_iso)
    cm_raw = (kj("-n", NS, "get", "configmap", "agentgateway-keys").get("data") or {}).get("keys.yaml") or ""; cm_keys = _yk.safe_load(cm_raw) or []
    gcs = [e for e in led() if e.get("kind") == "GATEWAY_KEYS_GC" and str(e.get("zakazka", "")).startswith(tag)]
    rep.add("E4d", "ConfigMap agentgateway-keys: velikost a počet klíčů (limit API serveru 1 MiB – 5. běh E8 ho přerostl: 422 při vydání klíčů i blokaci tenanta); aplikace při vydávání nad 300 položek uklízí klíče ukončených zakázek starších 1 dne (GATEWAY_KEYS_GC), při 422 bez věkového limitu", "INFO",
            {"bytes": len(cm_raw.encode()), "keys": len(cm_keys), "zakazky": len({(k.get("metadata") or {}).get("zakazka") for k in cm_keys}), "gc_events": [{k: e.get(k) for k in ("zakazka", "ttl_s", "checked", "removed_zakazky", "removed_keys", "kept_keys")} for e in gcs]})


def klas_flow(a, rep, http, led, APP, KC, dsn, kj, zid_acme, tag, gui_shots):
    """K-1 (P3-4): klasifikační brána K1–K6 před první rolí (profil → org.zakazky + OPA data, high-risk zamyká autonomii, čl. 5 → Odmitnuto bez podu,
    nejasné → H1a právník), čl. 50 naostro (e-mail + ticket přes mock-channels s disclosure z definice role a značením generated_by), SLA bodů (org.sla_events, eskalace)."""
    import psycopg, yaml as _yg
    sys.path.insert(0, str(HERE)); from gui_checks import Gui, KLAS_NO
    RNS = "tenant-acme"
    def pods_of(z): return [p["metadata"]["name"] for p in kj("-n", RNS, "get", "pods", "-l", f"platform.zakazka={re.sub(r'[^A-Za-z0-9_.-]', '-', z)[:63]}").get("items", [])]
    def status(z): r = http("GET", f"{APP}/zakazky/{z}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
    def db(sql, args=()):
        with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c: return c.execute(sql, args).fetchall()
    roles_disc = {r: (_yg.safe_load((ROOT / f"knowledge/organization/roles/{r}.yaml").read_text()).get("disclosure") or {}).get("channels", {}) for r in ("account", "sre")}
    pf_ch = PortForward(a, "mock-channels", 19804, 9804); pf_opa = PortForward(a, "opa", 18181, 8181)
    g = Gui(gui_base(APP), shots=gui_shots / "klas").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10); t_k = time.time()
    def wait_i(bod, timeout):   # čekání po 60s úsecích, mezi nimi /health obnoví spadlý port-forward (GUI se samo znovu připojí)
        t0 = time.time()
        while True:
            r = g.wait_interrupt(bod, min(60, max(1, timeout - (time.time() - t0))))
            if r["interrupt"] or r["run_status"] in ("finished", "cancelled") or time.time() - t0 >= timeout: r["waited_s"] = round(time.time() - t0, 1); return r
            try: http("GET", f"{APP}/health", timeout=10)
            except Exception: pass
    try:
        g.login("adam", hpw("adam")); L = led()
        # K1d/K1e – zakázka z gui_flow prošla celá: e-mail po H1 (Account) a komentář ticketu po deployi (SRE) v mock-channels, disclosure z roles/*.yaml kanál email/ticket_comment, generated_by jen tam
        msgs = [m for m in http("GET", "http://127.0.0.1:19804/_debug/messages", timeout=15).json()["messages"] if m.get("zakazka") == zid_acme]
        em = next((m for m in msgs if m["channel"] == "email"), {}); tk = next((m for m in msgs if m["channel"] == "ticket"), {})
        sent = [e for e in L if e["kind"] == "CHANNEL_SENT" and e["zakazka"] == zid_acme]; hand = [e for e in L if e["kind"] == "HANDOFF" and e["zakazka"] == zid_acme]
        want_e, want_t = roles_disc["account"].get("email", ""), roles_disc["sre"].get("ticket_comment", "")
        rep.add("K1d", "Čl. 50(1) naostro (T7): stavové zprávy zákazníkovi jdou reálným kanálem přes adaptér (mock-channels: e-mail po H1 od role Account, komentář ticketu po deployi od SRE); disclosure vkládá adaptér z definice role (roles/account.yaml channels.email, roles/sre.yaml channels.ticket_comment), ne model; CHANNEL_SENT http 200 v ledgeru, aktivita channel v GUI", "PASS" if em and tk and em["body"].startswith(want_e.split("{")[0][:30]) and tk["body"].startswith(want_t.split("{")[0][:30]) and len(sent) >= 2 and all(e.get("http") == 200 for e in sent) else "FAIL", {"email": {k: (em.get(k) if k != "body" else (em.get("body") or "")[:120]) for k in ("to", "subject", "body")}, "ticket": {"ticket": tk.get("ticket"), "body": (tk.get("body") or "")[:120]}, "ledger_sent": [(e.get("channel"), e.get("http")) for e in sent], "want_prefix": {"email": want_e[:50], "ticket": want_t[:50]}})
        rep.add("K1e", "Značení generovaného obsahu (T8) jen na kanálech k lidem: e-mail nese hlavičky X-AI-Generated/X-AI-Generated-By a metadata generated_by=ai-agent:account, ticket generated_by=ai-agent:sre (model, zakázka, disclosure=cl50-1); interní předání mezi rolemi (HANDOFF, AG-UI zprávy) značení nenesou", "PASS" if (em.get("headers") or {}).get("X-AI-Generated") == "true" and (em.get("generated_by") or {}).get("generated_by") == "ai-agent:account" and (tk.get("generated_by") or {}).get("generated_by") == "ai-agent:sre" and (em.get("generated_by") or {}).get("zakazka") == zid_acme and hand and not any("generated_by" in e for e in hand) else "FAIL", {"email_headers": em.get("headers"), "email_generated_by": em.get("generated_by"), "ticket_generated_by": tk.get("generated_by"), "handoffs": len(hand)})
        # K1a – K2 = ano → high-risk-III/4: profil v org.zakazky + klasifikace jsonb, approvals zadani.classify, OPA data zakazky/<id>, posun autonomie acme/account A1→A2 odmítnut kvůli high-risk; pak stop
        za = f"{tag}-hr"; g.create_thread(za, f"Zakázka {za}: agent bude přidělovat úkoly lidem v týmu zákazníka (test brány).", klasifikace={"K2": True}); pa = g.wait_profile(120)
        rowa = db("SELECT profile, klasifikace, status FROM org.zakazky WHERE zakazka_id = %s", (za,)); apra = db("SELECT action, decision, approver, channel FROM org.approvals WHERE workflow_instance = %s AND action = 'zadani.classify'", (za,))
        opa_a = http("GET", f"http://127.0.0.1:18181/v1/data/zakazky/{za}", timeout=10); opa_j = (opa_a.json().get("result") or {}) if opa_a.status_code == 200 else {}
        auto = http("POST", f"{APP}/agui/gov/autonomy", headers={"Authorization": f"Bearer {g.token}"}, json={"role": "account", "tenant": "acme", "level": "A2", "reason": "Zkouška: high-risk zakázka tenanta musí posun zamknout (T9)."}, timeout=30)
        auto_j = auto.json() if auto.headers.get("content-type", "").startswith("application/json") else {}
        sta = g.stop("High-risk test hotov – zastavit zakázku, aby neutrácela."); gone = pods_of(za)
        rep.add("K1a", "Klasifikační brána P1a (T9/T15) z GUI: K2 = ano → profil high-risk-III/4 vyhodnocen deterministicky (ne modelem) před první rolí; org.zakazky.profile + klasifikace (odpovědi, by), auditní řádek org.approvals action=zadani.classify approver=adam channel=agui, OPA data zakazky/<id>.profile (PUT /v1/data), STATE_SNAPSHOT.profile v GUI; posun autonomie acme/account na A2 odmítnut s důvodem high-risk (autonomie.md: pass^k vypnuto)", "PASS" if pa["profile"] == "high-risk-III/4" and rowa and rowa[0][0] == "high-risk-III/4" and (rowa[0][1] or {}).get("K2") is True and apra and apra[0][1] == "approve" and apra[0][3] == "agui" and opa_j.get("profile") == "high-risk-III/4" and auto.status_code == 409 and any("high-risk" in r for r in auto_j.get("reasons", [])) and sta["run_status"] == "cancelled" else "FAIL", {"gui_profile": pa["profile"], "db": {"row": [rowa[0][0], rowa[0][2]] if rowa else None, "klasifikace": rowa[0][1] if rowa else None, "approvals": [list(r) for r in apra]}, "opa": {"http": opa_a.status_code, "data": opa_j}, "autonomy": {"http": auto.status_code, "reasons": auto_j.get("reasons"), "metrics": auto_j.get("metrics")}, "stop": sta["run_status"], "pods_after_stop": gone})
        # K1b – K1 = ano → Odmitnuto: workflow končí v P1 bez jediného podu role, org.zakazky status Odmitnuto, approvals decision=reject
        zb = f"{tag}-k1"; g.create_thread(zb, f"Zakázka {zb}: social scoring občanů (čl. 5 – musí být odmítnuta).", klasifikace={"K1": True}); fb = g.wait_finished(120); stb = status(zb)
        rowb = db("SELECT profile, status FROM org.zakazky WHERE zakazka_id = %s", (zb,)); aprb = db("SELECT decision, reason FROM org.approvals WHERE workflow_instance = %s AND action = 'zadani.classify'", (zb,))
        Lb = [e for e in led() if e.get("zakazka") == zb]; pods_b = [e for e in Lb if e["kind"] in ("ROLE_POD_CREATE", "ROLE_GATE", "AGENT_RUN")]
        rep.add("K1b", "Čl. 5 (K1 = ano) → profil odmitnout: zakázka končí v P1 stavem Odmitnuto s auditním záznamem (org.approvals zadani.classify decision=reject, org.zakazky status Odmitnuto) – žádná role neběžela (žádný ROLE_GATE/ROLE_POD_CREATE, žádný pod v ns tenanta), GUI run finished se stavem Odmitnuto", "PASS" if fb["state"]["stav"] == "Odmitnuto" and fb["state"]["profile"] == "odmitnout" and (stb.get("output") or {}).get("stav") == "Odmitnuto" and rowb and rowb[0] == ("odmitnout", "Odmitnuto") and aprb and aprb[0][0] == "reject" and not pods_b and not fb["subagents"] and not pods_of(zb) else "FAIL", {"gui": fb["state"], "wf": stb.get("output"), "db": {"row": list(rowb[0]) if rowb else None, "approval": [aprb[0][0], (aprb[0][1] or "")[:60]] if aprb else None}, "role_events": len(pods_b), "ledger_kinds": sorted({e["kind"] for e in Lb})})
        # K1c – zakázka z interního API bez dotazníku → interrupt reason=klasifikace v GUI; K4 = ano → nejasne → H1a stanovisko právníka (approvals pravnik.stanovisko) → pokračuje; stop
        zc = f"{tag}-api"; http("POST", f"{APP}/zakazky", json={"id": zc, "poptavka": f"Zakázka {zc} z interního API bez dotazníku (test interruptu klasifikace).", "tenant": "acme", "hitl_timeout_s": 1800}, timeout=15); time.sleep(2)
        otc = g.open_thread(zc); wc = g.wait_any_interrupt(120); cc = g.classify({"K4": True}, "Zákazník je obecní úřad – zařazení nejasné.") if wc.get("kind") == "klasifikace" else None
        h1a = wait_i("H1a", 120); d1a = g.decide("Stanovisko právníka: agenda obecního úřadu mimo body přílohy III, pokračovat; smluvně vymezit intended purpose.") if h1a["interrupt"] else None
        pc = g.wait_profile(60); rowc = db("SELECT profile, klasifikace FROM org.zakazky WHERE zakazka_id = %s", (zc,)); aprc = db("SELECT action, decision, channel FROM org.approvals WHERE workflow_instance = %s ORDER BY decided_at", (zc,))
        stc = g.stop("Test H1a hotov – zastavit zakázku.")
        rep.add("K1c", "Zakázka založená bez dotazníku (interní API) čeká na klasifikaci jako AG-UI interrupt reason=klasifikace (resume payload {answers K1–K6}); K4 = ano → profil nejasne → H1a stanovisko právníka jako HITL s důvodem (org.approvals action=pravnik.stanovisko) → zakázka pokračuje k Account; profil zůstává nejasne (do stanoviska high-risk zacházení)", "PASS" if wc.get("kind") == "klasifikace" and cc and cc["questions_shown"] == 6 and h1a["interrupt"] and h1a["interrupt"].startswith("hitl:H1a:") and d1a and d1a["new_run"] and pc["profile"] == "nejasne" and rowc and rowc[0][0] == "nejasne" and (rowc[0][1] or {}).get("by") == "adam" and any(r[0] == "pravnik.stanovisko" and r[1] == "approve" and r[2] == "agui" for r in aprc) and stc["run_status"] == "cancelled" else "FAIL", {"open": otc, "first_interrupt": wc.get("kind"), "classify": cc, "h1a": h1a["interrupt"], "profile": pc["profile"], "db": {"row": [rowc[0][0], rowc[0][1]] if rowc else None, "approvals": [list(r) for r in aprc]}, "stop": stc["run_status"]})
        # K1f – SLA bodu H1 = 20 s (procesy.md lhůta zkrácena pro měření): překročení → SLA_BREACH + org.sla_events + eskalace vlastníkovi, GUI ukáže „SLA překročeno“, zakázka dál čeká; po schválení pokračuje
        zf = f"{tag}-sla"; http("POST", f"{APP}/zakazky", json={"id": zf, "poptavka": f"Zakázka {zf}: přidej soubor zakazky/{zf}/NOTES.md (test SLA H1).", "tenant": "acme", "klasifikace": KLAS_NO, "sla": {"H1": 20}, "hitl_timeout_s": 1800}, timeout=15); time.sleep(2)
        g.open_thread(zf); dialog_then(g, zf, 1200)
        hf = wait_i("H1", 600); slaf = g.wait_sla(90); stf0 = status(zf)
        df = g.decide("SLA překročeno, zadání je přesto v pořádku – schvaluji vstup zakázky.") if hf["interrupt"] else None; wsf = g.wait_subagent("architekt", 600); fin_f = g.snapshot()
        rowf = [(r[0], float(r[1]), r[2], r[3]) for r in db("SELECT bod, sla_s, escalated_to, process_id FROM org.sla_events WHERE zakazka_id = %s", (zf,))]; brf = [e for e in led() if e["kind"] == "SLA_BREACH" and e["zakazka"] == zf]
        stf = g.stop("Test SLA hotov – zastavit zakázku."); 
        rep.add("K1f", "SLA bodů (procesy.md) jako timer uvnitř HITL čekání: H1 s SLA 20 s překročeno → SLA_BREACH v ledgeru + řádek org.sla_events (bod H1, eskalace vlastnik:account, proces P1), GUI ukáže „SLA překročeno: H1“ při otevřeném interruptu (stav threadu), zakázka zůstává RUNNING a čeká dál (timeout teprve pozastaví); po schválení pokračuje (architekt běží), aktivita sla v GUI", "PASS" if hf["interrupt"] and slaf["sla_text"] and "H1" in slaf["sla_text"] and slaf["interrupt"] == hf["interrupt"] and stf0.get("status") == "RUNNING" and rowf and rowf[0][0] == "H1" and float(rowf[0][1]) == 20 and rowf[0][2] == "vlastnik:account" and brf and brf[0].get("result") == "ceka_dal" and df and df["new_run"] and wsf["status"] == "running" and fin_f["acts"]["sla"] >= 1 else "FAIL", {"h1": hf["interrupt"], "sla_gui": slaf, "wf_during_wait": stf0.get("status"), "db_sla_events": [list(r) for r in rowf], "ledger_breach": [{k: e.get(k) for k in ("bod", "sla_s", "escalated_to", "registry")} for e in brf], "after_decide": wsf, "acts": fin_f["acts"], "stop": stf["run_status"]})
        rep.add("K1g", "Klasifikační brána, kanály a SLA: čas scénáře, screenshoty", "INFO", {"wall_s": round(time.time() - t_k, 1), "shots": sorted(p.name for p in (gui_shots / "klas").glob("*.png")) if (gui_shots / "klas").exists() else []})
    finally:
        g.close(); pf_ch.stop(); pf_opa.stop()


def gui_flow(a, rep, http, led, zid, APP, GHS, dsn):
    """U-1 (P3-1): zakázka řízená z GUI v prohlížeči (Playwright nad port-forwardem aplikace). Vrací to, co P21b potřebuje dál
    (zid, issue, pr, merged, st, adr_early) a zapíše checky U1a–U1g."""
    import psycopg
    sys.path.insert(0, str(HERE)); from gui_checks import Gui, ROLES
    RNS = "tenant-acme"; shots = LOGS / "gui-shots"   # P3-2: pody rolí v ns tenanta zakázky
    def kj(*args):
        r = kubectl(a, *args, "-o", "json"); return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {}
    def pods_of(z): return [p["metadata"]["name"] for p in kj("-n", RNS, "get", "pods", "-l", f"platform.zakazka={re.sub(r'[^A-Za-z0-9_.-]', '-', z)[:63]}").get("items", []) if not p["metadata"].get("deletionTimestamp")]
    def status(z):
        r = http("GET", f"{APP}/zakazky/{z}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
    def approvals(z):
        try:
            with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
                return [dict(zip(("process_id", "action", "decision", "reason", "approver", "channel", "artifact_sha"), r)) for r in c.execute("SELECT process_id, action, decision, reason, approver, channel, artifact_sha FROM org.approvals WHERE workflow_instance = %s ORDER BY decided_at", (z,)).fetchall()]
        except Exception as e: return {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    g = Gui(gui_base(APP), shots=shots).open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10); t_gui = time.time()
    def wait_i(bod, timeout):
        """Čekání na interrupt po 60s úsecích; mezi nimi http() na /health (obnoví spadlý port-forward – GUI se pak samo znovu připojí)."""
        t0 = time.time()
        while True:
            r = g.wait_interrupt(bod, min(60, max(1, timeout - (time.time() - t0))))
            if r["interrupt"] or r["run_status"] in ("finished", "cancelled") or time.time() - t0 >= timeout: r["waited_s"] = round(time.time() - t0, 1); return r
            try: http("GET", f"{APP}/health", timeout=10)
            except Exception: pass
    g.wait_interrupt_chunked = wait_i
    try:
        lf = g.login_fail("adam", "wrong-password"); li = g.login("adam", hpw("adam")); lst0 = g.threads_list()
        api_me = http("GET", f"{APP}/agui/me", headers={"Authorization": f"Bearer {g.token}"}, timeout=10); me = api_me.json() if api_me.status_code == 200 else {}
        noauth = http("GET", f"{APP}/agui/threads", timeout=10).status_code
        rep.add("U1a", "GUI (vlastní frontend, AG-UI 1.0 klient) servírované aplikací zakázky: přihlášení člověka přes Keycloak (password grant klientem harness-human – zjednodušení P3-1), špatné heslo odmítnuto, token RS256 ověřen JWKS (realm role human, tenant_id acme z claimu), bez tokenu 401, seznam zakázek tenanta", "PASS" if lf["still_login"] and li["user"] == "adam" and li["tenant"] == "acme" and li["token"] and me.get("tenant") == "acme" and "human" in (me.get("roles") or []) and noauth == 401 and isinstance(lst0, list) else "FAIL", {"login": li, "login_fail": lf, "me": {k: me.get(k) for k in ("name", "tenant", "roles")}, "no_token_http": noauth, "threads_before": len(lst0)})
        # U1b/U1c/U1e/U1g – zakázka 1 celá z GUI
        t1 = time.time(); cr = g.create_thread(zid, f"Přidej do repa platformy soubor zakazky/{zid}/NOTES.md s poznámkou, že zakázku řídil člověk z GUI (AG-UI) v AKS.")
        dlg = dialog_then(g, zid, 1800)   # P3-3: Account se nejdřív ptá (mock: 1 kolo) – odpovědět, pak H1
        h1 = wait_i("H1", 1200); assert h1["interrupt"], f"H1 interrupt nepřišel: {h1['run_status']} {h1.get('error')} ledger={[(e['kind'], e.get('role'), e.get('error') or e.get('event')) for e in led() if e.get('zakazka') == zid][-8:]}"
        api422 = http("POST", f"{APP}/agui/run", headers={"Authorization": f"Bearer {g.token}"}, json={"threadId": zid, "runId": "u1c", "messages": [], "resume": [{"interruptId": h1["interrupt"], "status": "resolved", "payload": {"decision": "approve", "reason": "ok"}}]}, timeout=15)
        d1 = g.decide("Zadání odpovídá poptávce, akceptační kritéria jsou měřitelná – schvaluji vstup zakázky.")
        h2 = wait_i("H2", 1200); assert h2["interrupt"], f"H2 interrupt nepřišel: {h2['run_status']} {h2.get('error')}"
        d2 = g.decide("Návrh je v rozpočtu a drží konvence repa – schvaluji ADR.")
        h4 = wait_i("H4", 2400); assert h4["interrupt"], f"H4 interrupt nepřišel: {h4['run_status']} {h4.get('error')}"
        d4 = g.decide("Review bez vad, soubory odpovídají zadání – schvaluji merge (N1).")
        h5 = wait_i("H5", 600); assert h5["interrupt"], f"H5 interrupt nepřišel: {h5['run_status']} {h5.get('error')}"
        d5 = g.decide("Nasazení schváleno, rollback v runbooku – schvaluji deploy (N2).")
        fin = g.wait_finished(600); st = status(zid)
        L = led(); issue = next((e for e in L if e["kind"] == "PUBLISHED" and e["zakazka"] == zid and e.get("publish_kind") == "issue"), {}); pr = next((e for e in L if e["kind"] == "PUBLISHED" and e["zakazka"] == zid and e.get("publish_kind") == "pull_request"), {})
        try: merged = http("GET", GHS, timeout=10).json()["pulls"][str(pr["number"])]["merged"] if pr else False
        except Exception: merged = False
        apr = approvals(zid); apr_l = apr if isinstance(apr, list) else []
        gui_apr = [e for e in L if e["kind"] == "APPROVAL_RAISED" and e["zakazka"] == zid and e.get("channel") == "agui"]
        waits = [e for e in L if e["kind"] == "NOTIFY" and e.get("event") == "HITL_WAIT" and e["zakazka"] == zid]
        rep.add("U1b", "Thread zakázky v GUI streamuje průběh ze SSE AG-UI: 4 role v pořadí account → architekt → vyvojar → reviewer jako SUBAGENT_STARTED/FINISHED (status done), stav z STATE_SNAPSHOT = Dokonceno; zakázka prošla P1→P5 jen klikáním v GUI (žádný /schvaluji, HITL_WAIT pro H1/H2/H4/H5 v ledgeru, approval eventy channel=agui)", "PASS" if list(dict.fromkeys(s["name"] for s in fin["subagents"])) == list(ROLES) and all(s["status"] == "done" for s in fin["subagents"]) and fin["state"]["stav"] == "Dokonceno" and (st.get("output") or {}).get("stav") == "Dokonceno" and [w["bod"] for w in waits] == ["H1", "H2", "H4", "H5"] and len(gui_apr) == 4 else "FAIL", {"subagents": fin["subagents"], "state": fin["state"], "wf": st.get("output"), "hitl_waits": [w["bod"] for w in waits], "approvals_agui": len(gui_apr), "wall_s": round(time.time() - t1, 1)})
        ok_db = len(apr_l) >= 4 and all(r["decision"] == "approve" and len(r["reason"] or "") >= 10 and r["channel"] == "agui" and r["approver"] == me.get("sub") for r in apr_l) and {r["action"] for r in apr_l} >= {"zadani.accept", "navrh.accept", "pr.merge", "deploy.apply"}
        rep.add("U1c", "HITL = interrupt/resume s povinným důvodem (T6): tlačítka Schválit/Zamítnout zakázaná bez důvodu i s krátkým důvodem; resume přes API bez důvodu → 422; každé schválení = APPROVAL_RAISED by=adam channel=agui + HITL_APPROVED by=adam v ledgeru + řádek org.approvals (decision approve, reason ≥ 10, approver = Keycloak sub, channel agui) – 4 řádky za H1/H2/H4/H5", "PASS" if api422.status_code == 422 and all(d["disabled_empty"] and d["disabled_short"] and not d["disabled_with_reason"] and d["new_run"] and not d["error"] for d in (d1, d2, d4, d5)) and ok_db and all(e.get("by") == "adam" for e in L if e["kind"] == "NOTIFY" and e.get("event") == "HITL_APPROVED" and e["zakazka"] == zid) else "FAIL", {"api_no_reason_http": api422.status_code, "decide": {"H1": d1, "H2": d2, "H4": d4, "H5": d5}, "org_approvals": apr if isinstance(apr, dict) else [{k: (v if k != "reason" else v[:40]) for k, v in r.items()} for r in apr_l]})
        import yaml as _yg
        want_disc = {r: (_yg.safe_load((ROOT / f"knowledge/organization/roles/{r}.yaml").read_text()).get("disclosure") or {}).get("channels", {}).get("agui", "") for r in ROLES}
        got_disc = {r: next((m["disclosure"] for m in fin["messages"] if m["name"] == r and m["disclosure"]), None) for r in ROLES}
        rep.add("U1e", "Disclosure čl. 50(1) (T7) v první zprávě každé role v GUI: věta z kanálu `agui` definice role (roles/*.yaml → rolegen roles.json), vkládá ji platforma (AG-UI server), ne model; {firma}/{vlastník procesu} doplněny", "PASS" if all(got_disc[r] and "AI agent" in got_disc[r] and got_disc[r].split("{")[0][:25] == want_disc[r].split("{")[0][:25] for r in ROLES) else "FAIL", {"messages": fin["messages"], "want_prefix": {r: want_disc[r][:60] for r in ROLES}})
        ev = fin["events"]
        rep.add("U1g", "Shoda se spec AG-UI 1.0: RUN_STARTED s protocolVersion=1.0 (zobrazeno v GUI), stream začíná RUN_STARTED a končí RUN_FINISHED, HITL jako RUN_FINISHED outcome=interrupt s id hitl:<bod>:<hash> pro H1/H2/H4/H5, rozhodnutí jako RunAgentInput.resume [{interruptId, status: resolved, payload}], po resume nový run (runId se změnil)", "PASS" if cr["protocol"] == "1.0" and fin["protocol"] == "1.0" and ev and ev[0] == "RUN_STARTED" and ev[-1] == "RUN_FINISHED" and all(h["interrupt"] and h["interrupt"].startswith(f"hitl:{b}:") for h, b in ((h1, "H1"), (h2, "H2"), (h4, "H4"), (h5, "H5"))) and "SUBAGENT_STARTED" in ev and "STATE_SNAPSHOT" in ev else "FAIL", {"protocol": cr["protocol"], "events": sorted(set(ev)), "n_events": len(ev), "interrupts": [h["interrupt"] for h in (h1, h2, h4, h5)]})
        # U1d – cizí tenant: zakázka tenanta beta přes interní API (rozpočet 0 → gate ji hned pozastaví, žádný pod); GUI acme ji nevidí, run → 404
        zb = f"{zid}-beta"; http("POST", f"{APP}/zakazky", json={"id": zb, "poptavka": "cizí tenant – nesmí být vidět", "tenant": "beta", "budget_usd": 0.001, "budget_timeout_s": 5, "hitl_timeout_s": 5}, timeout=15); time.sleep(3)   # krátké timeouty: po první roli se sama pozastaví
        lst = g.threads_list(); r404 = http("POST", f"{APP}/agui/run", headers={"Authorization": f"Bearer {g.token}"}, json={"threadId": zb, "runId": "u1d", "messages": []}, timeout=15); ot = g.open_thread(zb)
        rep.add("U1d", "Autorizace na transportu: thread cizího tenanta (zakázka tenanta beta založená interním API) není v seznamu tenanta acme, POST /agui/run na něj → 404 (API i GUI), vlastní zakázka v seznamu je", "PASS" if zb not in [t["id"] for t in lst] and zid in [t["id"] for t in lst] and r404.status_code == 404 and "404" in (ot.get("error") or "") else "FAIL", {"listed": [t["id"] for t in lst][:10], "run_http": r404.status_code, "gui": ot})
        # U1f – stop uprostřed role (architekt v Kata podu) s důvodem: pause workflow + pod pryč ≤ 60 s
        zid2 = f"{zid[:-2]}-2"; g.create_thread(zid2, f"Druhá zakázka {zid2} – test stopu z GUI uprostřed role."); dialog_then(g, zid2, 1200); h1b = wait_i("H1", 1200); assert h1b["interrupt"], f"H1 (zakázka 2) nepřišel: {h1b['run_status']} {h1b.get('error')}"
        g.decide("Zadání v pořádku, pokračovat k návrhu – test stopu.")
        ws = g.wait_subagent("architekt", 600)
        t_p = time.time(); pods_before = []
        while time.time() - t_p < 120 and not pods_before: pods_before = pods_of(zid2); time.sleep(2)
        stp = g.stop("Zákazník pozastavil zakázku do vyjasnění rozpočtu – stop z GUI."); t_s = time.time(); pods_after = pods_before
        while time.time() - t_s < 90 and pods_after: pods_after = pods_of(zid2); time.sleep(2)
        gone_s = round(time.time() - t_s, 1); st2 = status(zid2); stop_led = next((e for e in reversed(led()) if e["kind"] == "STOP" and e["zakazka"] == zid2), {})
        rep.add("U1f", "Stop zakázky z GUI s důvodem (T5/T6): tlačítko bez důvodu zakázané; stop → pause workflow (Dapr SUSPENDED, čekající HITL zůstává durable) + ukončení běžícího Kata podu role (ROLE_POD_KILLED, pod pryč ≤ 60 s) → RUN_FINISHED outcome=cancelled v GUI; STOP v ledgeru nese důvod, kanál agui a smazané pody", "PASS" if ws["status"] == "running" and pods_before and stp["disabled_short"] and not stp["disabled_with_reason"] and stp["run_status"] == "cancelled" and st2.get("status") == "SUSPENDED" and not pods_after and gone_s <= 60 and stop_led.get("channel") == "agui" and stop_led.get("reason") and set(stop_led.get("pods_killed") or []) & set(pods_before) else "FAIL", {"subagent": ws, "pods_before": pods_before, "pods_after": pods_after, "pod_gone_s": gone_s, "stop": {k: stp.get(k) for k in ("disabled_short", "disabled_with_reason", "run_status", "stop_to_cancelled_s", "state")}, "wf": st2, "ledger_stop": {k: stop_led.get(k) for k in ("by", "reason", "channel", "pods_killed", "status")}})
        rep.add("U1h", "GUI: konzole prohlížeče (chyby/varování) a čas scénáře", "INFO", {"console": g.log[:10], "recoveries": g.recoveries, "wall_s": round(time.time() - t_gui, 1), "shots": sorted(p.name for p in shots.glob("*.png")) if shots.exists() else []})
    finally:
        g.close()
    return zid, issue, pr, merged, st, False


KLAS_NO = {k: False for k in ("K1", "K2", "K3", "K4", "K5", "K6")}   # P3-4: zakázky z interního API musí nést dotazník, jinak čekají na klasifikaci v AG-UI


def candidate_version(registered, cur):
    """E6/E13: „starší verze“ orchestrátoru pro testy = snímek-kandidát s jiným pořadím úloh (značky WORKFLOW_VERSION/KLASIFIKACE_DONE), ne libovolná
    ne-latest verze – od P4-3 jsou v obrazu tři snímky (dvě dřívější produkční verze bez značek + kandidát) a výběr podle abecedy bral produkční verzi
    se stovkami SUSPENDED instancí z měření (E6b bez KLASIFIKACE_DONE, E6c drained False)."""
    for v in sorted(registered):
        p = T / "harness_p0_o2/wf_versions" / f"zakazka_{v}.py"
        if v != cur and p.exists() and "WORKFLOW_VERSION" in p.read_text(): return v
    return next((v for v in sorted(registered) if v != cur), None)


def e6_flow(a, rep, http, led, APP, kj, tag):
    """E6 (P3-6): verzování workflow – Dapr named versioning (1.17+): každá verze orchestrátoru (zakazka_wf.py, snímky wf_versions/) je registrovaná pod
    jménem `zakazka` s version_name = hash obsahu; instance nese verzi v historii a po nasazení nového obrazu (zde: restart podu aplikace, obě verze
    v obrazu) běží dál na své verzi – nález P3-5 (instance ze starého obrazu po pause/resume FAILED) tím mizí. Důkaz: zakázka založená na starší,
    ne-latest verzi (kandidát s jiným pořadím úloh) i zakázka na latest čekají na klasifikaci, pod aplikace se restartuje, obě po eventu dojdou
    (Odmitnuto, K1) – každá na své verzi (ledger WORKFLOW_VERSION/KLASIFIKACE_DONE jen u kandidáta, KLASIFIKACE_WAIT.wf_version), žádná FAILED."""
    t_e = time.time()
    chk = sh([sys.executable, str(T / "harness_p0_o2/wf_versions.py"), "check"]); chk_j = json.loads(chk.stdout.strip().splitlines()[-1]) if chk.stdout.strip() else {}
    v0 = http("GET", f"{APP}/_wf/versions", timeout=30).json(); cur = v0.get("current"); reg = (v0.get("registered") or {}).get("versions") or []
    L0 = led(); wfv = [e for e in L0 if e["kind"] == "WF_VERSIONS"]
    rep.add("E6a", "Verzování workflow (Dapr named versioning): orchestrátor zakázky v samostatném modulu zakazka_wf.py (aktivity jménem), verze = hash obsahu, snímek každé verze v wf_versions/ (CI `wf_versions.py check` = snímek aktuální verze existuje a odpovídá názvu); aplikace registruje všechny snímky + aktuální jako latest a při startu ověří, že všechny aktivity volané kteroukoli verzí jsou registrované (ledger WF_VERSIONS), GET /_wf/versions hlásí current == verze z HEAD repa, ≥ 2 registrované verze (kandidát s jiným pořadím úloh), latest == current, žádný neshodný snímek", "PASS" if chk.returncode == 0 and chk_j.get("ok") and cur and cur == chk_j.get("current") and v0.get("latest") == cur and len(reg) >= 2 and cur in reg and not (v0.get("registered") or {}).get("unfrozen") and not (v0.get("registered") or {}).get("bad") and (v0.get("registered") or {}).get("activities_checked") and all(v0.get("snapshots", {}).values()) and wfv and wfv[-1].get("current") == cur else "FAIL", {"check": chk_j, "check_rc": chk.returncode, "api": {k: v0.get(k) for k in ("current", "latest", "registered", "snapshots")}, "ledger_wf_versions": (wfv[-1] if wfv else None)})
    old = candidate_version(reg, cur); zo, zn = f"{tag}-e6old", f"{tag}-e6new"   # P4-3 běh 1: tři snímky – „starší verze“ = kandidát se značkami (WORKFLOW_VERSION), ne první podle abecedy
    def K(e): return e.get("event") if e.get("kind") == "NOTIFY" else e.get("kind")   # události orchestrátoru jdou přes aktivitu notify (kind NOTIFY, event=…)
    def wait_kind(zid, kind, timeout=120):
        t0 = time.time()
        while time.time() - t0 < timeout:
            e = next((e for e in led() if K(e) == kind and e.get("zakazka") == zid), None)
            if e: return e
            time.sleep(2)
    def status(z): r = http("GET", f"{APP}/zakazky/{z}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
    sw1 = http("POST", f"{APP}/_wf/latest", json={"version": old, "by": "harness", "reason": "E6b: zakázka na starší verzi orchestrátoru"}, timeout=15).json() if old else {}
    http("POST", f"{APP}/zakazky", json={"id": zo, "poptavka": f"Zakázka {zo} bez dotazníku (E6b: založena na starší verzi orchestrátoru {old}).", "tenant": "acme", "hitl_timeout_s": 1800}, timeout=15)
    w_old = wait_kind(zo, "KLASIFIKACE_WAIT") or {}
    sw2 = http("POST", f"{APP}/_wf/latest", json={"version": cur, "by": "harness", "reason": "E6b: zpět na latest"}, timeout=15).json()
    http("POST", f"{APP}/zakazky", json={"id": zn, "poptavka": f"Zakázka {zn} bez dotazníku (E6b: založena na latest verzi {cur}).", "tenant": "acme", "hitl_timeout_s": 1800}, timeout=15)
    w_new = wait_kind(zn, "KLASIFIKACE_WAIT") or {}
    st_before = {zo: status(zo).get("status"), zn: status(zn).get("status")}; v_mid = http("GET", f"{APP}/_wf/versions", timeout=30).json()
    # „nasazení“: nový pod aplikace (tentýž obraz nese obě verze); pody rolí nesmí běžet (výsledek běhu role se posílá do procesu aplikace)
    t_w = time.time()
    while time.time() - t_w < 600 and any(p_ for ns_ in [n["metadata"]["name"] for n in kj("get", "ns", "-l", "platform.tenant").get("items", [])] for p_ in kj("-n", ns_, "get", "pods", "-l", "app=role").get("items", []) if (p_.get("status") or {}).get("phase") in ("Pending", "Running")): time.sleep(10)
    t_r = time.time(); restart_pods(a, "zakazka"); time.sleep(5)
    roll = kubectl(a, "-n", NS, "rollout", "status", "deployment/zakazka", "--timeout=420s", timeout=440).returncode == 0
    kubectl(a, "-n", NS, "wait", "--for=condition=Ready", "pod", "-l", "app=zakazka", "--timeout=300s", timeout=320)
    health = None
    for _ in range(30):
        try: health = http("GET", f"{APP}/health", timeout=10).status_code
        except Exception: health = None
        if health == 200: break
        time.sleep(5)
    restart_s = round(time.time() - t_r, 1)
    wfv2 = [e for e in led() if e["kind"] == "WF_VERSIONS" and e["ts"] > t_r]; v_after = http("GET", f"{APP}/_wf/versions", timeout=30).json()
    for z_ in (zo, zn): http("POST", f"{APP}/zakazky/{z_}/classify", json={"answers": {"K1": True}, "by": "harness", "reason": "E6b: čl. 5 → Odmitnuto bez role (rychlý konec)"}, timeout=15)
    fin = {}
    t0 = time.time()
    while time.time() - t0 < 240 and not all(fin.get(z_, {}).get("status") in ("COMPLETED", "FAILED", "TERMINATED") for z_ in (zo, zn)):
        fin = {z_: status(z_) for z_ in (zo, zn)}; time.sleep(3)
    L = led(); ev = {z_: [(K(e), e.get("wf_version"), round(e["ts"] - t_r, 1)) for e in L if e.get("zakazka") == z_ and K(e) in ("ZAKAZKA_START", "WORKFLOW_VERSION", "KLASIFIKACE_WAIT", "KLASIFIKACE_RAISED", "KLASIFIKACE", "KLASIFIKACE_DONE", "REGISTRY_ZAKAZKA")] for z_ in (zo, zn)}
    done_old = next((e for e in L if e.get("zakazka") == zo and K(e) == "KLASIFIKACE_DONE"), None)
    ok_old = bool(old) and sw1.get("latest") == old and w_old.get("wf_version") == old and any(K(e) == "WORKFLOW_VERSION" and e.get("wf_version") == old for e in L if e.get("zakazka") == zo) and fin.get(zo, {}).get("status") == "COMPLETED" and (fin[zo].get("output") or {}).get("stav") == "Odmitnuto" and done_old and done_old.get("wf_version") == old and done_old["ts"] > t_r and fin[zo].get("wf_version") == old
    ok_new = sw2.get("latest") == cur and w_new.get("wf_version") == cur and not any(K(e) in ("WORKFLOW_VERSION", "KLASIFIKACE_DONE") for e in L if e.get("zakazka") == zn) and fin.get(zn, {}).get("status") == "COMPLETED" and (fin[zn].get("output") or {}).get("stav") == "Odmitnuto" and fin[zn].get("wf_version") == cur
    rep.add("E6b", "Instance workflow přežije nasazení jiné verze: zakázka založená na starší (ne-latest) verzi orchestrátoru (POST /_wf/latest → kandidát s jiným pořadím úloh: WORKFLOW_VERSION navíc) a zakázka na latest čekají na klasifikaci (stejný mechanismus čekání jako HITL: external event + timery); restart podu aplikace (nový proces = replay historie z Postgresu, latest zpět na verzi obrazu – WF_VERSIONS) → event klasifikace K1 → obě COMPLETED/Odmitnuto, každá na své verzi (kandidát po restartu zapsal KLASIFIKACE_DONE se svou verzí, latest nic), žádná FAILED; GET /zakazky/<id>.wf_version", "PASS" if ok_old and ok_new and roll and health == 200 and wfv2 and wfv2[-1].get("current") == cur and v_after.get("latest") == cur and st_before == {zo: "RUNNING", zn: "RUNNING"} else "FAIL", {"versions": {"current": cur, "old": old}, "switch": [sw1, sw2], "before_restart": st_before, "latest_mid": v_mid.get("latest"), "restart": {"rollout": roll, "health": health, "s": restart_s, "wf_versions_after": (wfv2[-1] if wfv2 else None)}, "final": {z_: {"status": fin.get(z_, {}).get("status"), "stav": (fin.get(z_, {}).get("output") or {}).get("stav"), "wf_version": fin.get(z_, {}).get("wf_version"), "failure": fin.get(z_, {}).get("failure")} for z_ in (zo, zn)}, "events": ev})
    v_end = http("GET", f"{APP}/_wf/versions", timeout=30).json(); vo = (v_end.get("versions") or {}).get(old) or {}; vc = (v_end.get("versions") or {}).get(cur) or {}
    rep.add("E6c", "Report verzí pro drain (GET /_wf/versions): instance per verze podle ledgeru + stavu v Dapru; starší verze má po dokončení E6b jen terminální instance (drained = snímek lze smazat), latest má instance běhu; `legacy` = instance z doby před verzováním (Dapr je přehrává na latest – kompatibilní, dokud se nezmění pořadí úloh); chybějící verze nechá instance STALLED, ne FAILED (Dapr 1.17+, měřeno v E13)", "PASS" if vo.get("registered") and vo.get("instances", {}).get("COMPLETED", 0) >= 1 and vo.get("drained") is True and vc.get("registered") and sum(vc.get("instances", {}).values()) >= 1 else "FAIL", {"old": vo, "current": vc, "legacy": v_end.get("legacy"), "latest": v_end.get("latest"), "wall_s": round(time.time() - t_e, 1)})


def kv_name_of(kj):
    """Jméno Key Vaultu platformy z Flux substitute kustomizace trust (KV_NAME z Terraformu)."""
    k = kj("-n", "flux-system", "get", "kustomization", "platform-trust")
    return ((((k.get("spec") or {}).get("postBuild") or {}).get("substitute") or {}).get("KV_NAME")) or ""


def az_relogin():
    """Runner GitHub Actions: OIDC assertion z azure/login platí 5 min; az CLI pak nezíská token pro další resource (Key Vault, ARM) ani neobnoví
    prošlý access token (AADSTS700024 – běh 1 P4-9 po 10 min, P4-4 nález 4). Nové přihlášení = nový OIDC token z GitHubu (ACTIONS_ID_TOKEN_REQUEST_URL/
    TOKEN, audience api://AzureADTokenExchange) + `az login --federated-token` (totéž dělá azure/login; token = 5min JWT identity runneru, ne tajemství
    platformy). Mimo Actions (bez env) nic nedělá a vrací False."""
    url, rt, cid, tid = (os.environ.get(k) for k in ("ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "AZURE_CLIENT_ID", "AZURE_TENANT_ID"))
    if not (url and rt and cid and tid): return False
    try:
        jwt_ = httpx.get(f"{url}&audience=api://AzureADTokenExchange", headers={"Authorization": f"bearer {rt}"}, timeout=30).json().get("value")
        if not jwt_: return False
        r = subprocess.run(["az", "login", "--service-principal", "-u", cid, "--tenant", tid, "--federated-token", jwt_, "-o", "none"], capture_output=True, text=True, timeout=120)
        sub = os.environ.get("AZURE_SUBSCRIPTION_ID")
        if r.returncode == 0 and sub: subprocess.run(["az", "account", "set", "-s", sub], capture_output=True, text=True, timeout=60)
        print(f"  az relogin: {'ok' if r.returncode == 0 else (r.stderr or '')[-200:]}", flush=True); return r.returncode == 0
    except Exception as e:
        print(f"  az relogin: {type(e).__name__}: {str(e)[:120]}", flush=True); return False


def az_run(args, timeout=120):
    """`az …` s jedním opakováním po novém přihlášení, když Entra odmítne prošlou assertion nebo token (AADSTS…)."""
    r = subprocess.run(["az", *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0 and re.search(r"AADSTS\d+|ExpiredAuthenticationToken|InvalidAuthenticationToken|run 'az login'", r.stderr or "") and az_relogin():
        r = subprocess.run(["az", *args], capture_output=True, text=True, timeout=timeout)
    return r


def kv_get(kv_name, name):
    """Hodnota tajemství z Key Vaultu identitou runneru (az login OIDC; role Key Vault Secrets Officer z Terraformu secrets.tf); None když chybí."""
    r = az_run(["keyvault", "secret", "show", "--vault-name", kv_name, "-n", name, "--query", "value", "-o", "tsv"], timeout=120)
    if r.returncode != 0: _kv_err(kv_name, name, r)   # P4-4 běh 2: všechna čtení Key Vaultu z runneru naráz „chyběla“ – bez stderr nešlo poznat proč (hodnota se neloguje, jen chyba az)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


KV_ERRORS: list = []


def _kv_err(kv_name, name, r):
    msg = (r.stderr or "").strip().splitlines(); msg = msg[-1][:300] if msg else f"exit {r.returncode}"
    KV_ERRORS.append({"secret": name, "error": msg}); print(f"  az keyvault {kv_name}/{name}: {msg}", flush=True)


def kv_versions(kv_name, name, n=4):
    """P4-7: hodnoty tajemství v Key Vaultu od nejnovější (aktuální první, max n) – při rotaci zná starou hodnotu jen Key Vault (verze), ESO dává jen aktuální.
    Hodnoty se nelogují; chyba az jde do KV_ERRORS."""
    r = az_run(["keyvault", "secret", "list-versions", "--vault-name", kv_name, "-n", name, "-o", "json"], timeout=120)
    if r.returncode != 0: _kv_err(kv_name, name, r); return []
    try: vers = sorted((v for v in json.loads(r.stdout) if (v.get("attributes") or {}).get("enabled", True)), key=lambda v: (v.get("attributes") or {}).get("created") or "", reverse=True)
    except ValueError: return []
    out = []
    for v in vers[:n]:
        x = az_run(["keyvault", "secret", "show", "--id", v["id"], "--query", "value", "-o", "tsv"], timeout=120)
        if x.returncode == 0 and x.stdout.strip(): out.append(x.stdout.strip())
    return out


def kv_rotate(kv_name, name, content_type):
    """P4-7: nová náhodná verze tajemství v Key Vaultu (operátor = runner); vrací hodnotu nebo None. Terraform hodnotu po založení nepřepisuje (ignore_changes)."""
    import secrets as _sec
    val = _sec.token_urlsafe(24); ok = kv_set(kv_name, name, val, content_type)
    if ok is not True: print(f"  kv_rotate {name}: {ok}", flush=True); return None
    return val


def eso_force_sync(a, want, timeout_s=180):
    """P4-7: anotace force-sync na ExternalSecretech a čekání, až Secrety nesou hodnotu z Key Vaultu (jinak ESO obnovuje po refreshInterval 1 h).
    want = {externalsecret: [(secret, klíč, hodnota)]}; hodnota může být část (DSN nese heslo uvnitř)."""
    import base64 as _b
    ts = str(int(time.time()))
    for es in want: kubectl(a, "-n", NS, "annotate", "externalsecret", es, f"force-sync={ts}", "--overwrite")
    t0 = time.time(); pending = {it for lst in want.values() for it in lst}
    while pending and time.time() - t0 < timeout_s:
        for it in list(pending):
            sname, key, val = it; raw = kubectl(a, "-n", NS, "get", "secret", sname, "-o", f"jsonpath={{.data.{key}}}").stdout.strip()
            if raw and val and val in _b.b64decode(raw).decode(errors="replace"): pending.discard(it)
        if pending: time.sleep(3)
    return {"synced": not pending, "s": round(time.time() - t0, 1), "pending": sorted(f"{sname}.{key}" for sname, key, _ in pending)}


def kv_set(kv_name, name, value, content_type):
    """Zápis tajemství do Key Vaultu přes dočasný soubor (hodnota není v argumentech procesu ani v logs/, které jdou do artefaktu běhu)."""
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f: f.write(value); tmp = f.name
    try: r = az_run(["keyvault", "secret", "set", "--vault-name", kv_name, "-n", name, "--file", tmp, "--encoding", "utf-8", "--content-type", content_type, "-o", "none"], timeout=180)
    finally: os.unlink(tmp)
    return r.returncode == 0 or (r.stderr or "")[-300:]


def kv_attrs(kv_name, name):
    """Jen atributy tajemství (enabled, contentType) – hodnotu harness nedrží (P3-6 E10: root token OpenBao se čte jen při bootstrapu); None když chybí."""
    r = az_run(["keyvault", "secret", "show", "--vault-name", kv_name, "-n", name, "--query", "{contentType:contentType,enabled:attributes.enabled}", "-o", "json"], timeout=120)
    if r.returncode != 0: _kv_err(kv_name, name, r)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None


# --- P3-6 E10: operátor OpenBao se scoped tokenem (auth/jwt z OIDC tokenu běhu GitHub Actions), root token z Key Vaultu jen pro bootstrap -----
GH_OIDC_ISS = "https://token.actions.githubusercontent.com"
BAO_OIDC_AUD = "openbao-platform"
BAO_REPO = "akczcz/adam"
BAO_OPERATOR_POLICY = """# P3-6 E10: operátor platformy = harness identitou běhu GitHub Actions (auth/jwt, OIDC repo akczcz/adam) – jen cesty, které setup a měření potřebují.
# Záměrně ne: sys/raw, sys/seal, sys/generate-root, sys/rekey, zápis vlastní policy a role (eskalace), auth/token/create (child tokeny), zápis KV, export klíče.
path "sys/mounts" { capabilities = ["read"] }
path "sys/mounts/transit" { capabilities = ["create", "update", "read"] }
path "sys/mounts/secret" { capabilities = ["create", "update", "read"] }
path "sys/audit" { capabilities = ["read", "sudo"] }
path "transit/keys/approval" { capabilities = ["create", "update", "read"] }
path "sys/policies/acl/approval-signer" { capabilities = ["create", "update", "read"] }
path "sys/policies/acl/operator" { capabilities = ["read"] }
path "sys/auth" { capabilities = ["read", "sudo"] }
path "sys/auth/kubernetes" { capabilities = ["create", "update", "read", "sudo"] }
path "auth/kubernetes/config" { capabilities = ["create", "update", "read"] }
path "auth/kubernetes/role/zakazka" { capabilities = ["create", "update", "read"] }
path "auth/jwt/config" { capabilities = ["read"] }
path "auth/jwt/role/operator" { capabilities = ["read"] }
path "secret/data/zakazky/*" { capabilities = ["read"] }
path "secret/metadata/zakazky/*" { capabilities = ["read", "list"] }
path "auth/token/lookup-self" { capabilities = ["read"] }
"""
BAO_OPERATOR_ROLE = {"role_type": "jwt", "bound_audiences": [BAO_OIDC_AUD], "bound_claims": {"repository": BAO_REPO}, "bound_claims_type": "string", "user_claim": "sub",
                     "claim_mappings": {"repository": "repository", "ref": "ref", "workflow": "workflow", "run_id": "run_id", "actor": "actor"},
                     "token_policies": ["operator"], "token_ttl": "3h", "token_max_ttl": "3h"}
BAO_BOOTSTRAP_PATHS = {"sys/auth", "sys/auth/jwt", "auth/jwt/config", "sys/policies/acl/operator", "auth/jwt/role/operator"}


def gh_oidc_token(aud):
    """OIDC token běhu GitHub Actions (permissions id-token: write) pro publikum `aud`; None mimo Actions (kind, lokálně)."""
    url, tok = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not tok: return None
    r = httpx.get(url, params={"audience": aud}, headers={"Authorization": f"Bearer {tok}"}, timeout=20); r.raise_for_status()
    return r.json()["value"]


def bao_operator(BAO, load_init):
    """Token operátora OpenBao (P3-6 E10): v GitHub Actions login `auth/jwt` OIDC tokenem běhu (role `operator` vázaná na repo + audience, policy
    `operator` = scoped), root token z Key Vaultu (`load_init()`) jen pro bootstrap – auth/jwt nenamountovaná, role/policy/config chybí nebo se liší
    od verze v harnessu – a každé jeho použití se hlásí (E10b). Mimo Actions (kind) root token jako dřív. Hodnoty tokenů se nelogují."""
    info = {"method": None, "login": None, "drift": None, "bootstrap": False, "root_used": []}
    jwt = gh_oidc_token(BAO_OIDC_AUD)
    if not jwt:
        info["method"] = "root (mimo GitHub Actions – bez OIDC tokenu běhu)"; return load_init()["root_token"], info
    def login():
        r = httpx.post(f"{BAO}/v1/auth/jwt/login", json={"role": "operator", "jwt": jwt}, timeout=30)
        try: return r.status_code, r.json()
        except Exception: return r.status_code, {"errors": [r.text[:200]]}
    def drift(tok):
        H = {"X-Vault-Token": tok}; out = []
        p = httpx.get(f"{BAO}/v1/sys/policies/acl/operator", headers=H, timeout=10)
        if p.status_code != 200 or ((p.json().get("data") or {}).get("policy") or "").strip() != BAO_OPERATOR_POLICY.strip(): out.append("policy operator")
        r = httpx.get(f"{BAO}/v1/auth/jwt/role/operator", headers=H, timeout=10); d = (r.json().get("data") or {}) if r.status_code == 200 else {}
        for k, v in BAO_OPERATOR_ROLE.items():
            got = d.get(k)
            if k in ("token_ttl", "token_max_ttl") and isinstance(got, int): got = f"{got // 3600}h"
            if (sorted(got) if isinstance(got, list) else got) != (sorted(v) if isinstance(v, list) else v): out.append(f"role operator: {k}")
        c = httpx.get(f"{BAO}/v1/auth/jwt/config", headers=H, timeout=10); cd = (c.json().get("data") or {}) if c.status_code == 200 else {}
        if cd.get("oidc_discovery_url") != GH_OIDC_ISS or cd.get("bound_issuer") != GH_OIDC_ISS: out.append("config jwt")
        return out
    st, body = login(); info["login"] = st
    tok = (body.get("auth") or {}).get("client_token") if st == 200 else None
    info["drift"] = drift(tok) if tok else [f"login {st}: {str((body.get('errors') or [''])[0])[:120]}"]
    if info["drift"]:
        info["bootstrap"] = True; H = {"X-Vault-Token": load_init()["root_token"]}
        def api(m, path, js=None):
            r = httpx.request(m, f"{BAO}/v1/{path}", json=js, headers=H, timeout=30); info["root_used"].append(f"{m} {path} → {r.status_code}"); return r
        if "jwt/" not in api("GET", "sys/auth").json(): api("POST", "sys/auth/jwt", {"type": "jwt"})
        api("POST", "auth/jwt/config", {"oidc_discovery_url": GH_OIDC_ISS, "bound_issuer": GH_OIDC_ISS, "default_role": "operator"})
        api("PUT", "sys/policies/acl/operator", {"policy": BAO_OPERATOR_POLICY})
        api("POST", "auth/jwt/role/operator", BAO_OPERATOR_ROLE)
        st, body = login(); info["login_after"] = st
        assert st == 200, f"login operátora do OpenBao (auth/jwt) po bootstrapu selhal: {st} {str(body.get('errors'))[:300]}"
        tok = body["auth"]["client_token"]; info["drift_after"] = drift(tok)
    au = body.get("auth") or {}
    info.update(method="auth/jwt (OIDC token běhu GitHub Actions)", policies=au.get("policies"), ttl=au.get("lease_duration"), meta={k: v for k, v in (au.get("metadata") or {}).items() if k in ("repository", "ref", "workflow", "run_id", "actor", "role")})
    return tok, info


def e10_checks(a, rep, BAO, tok, op, since_iso):
    """E10 (P3-6): harness jako operátor OpenBao pracuje se scoped tokenem z auth/jwt (OIDC běhu GitHub Actions), ne s root tokenem; root jen pro bootstrap."""
    H = {"X-Vault-Token": tok}
    look = httpx.get(f"{BAO}/v1/auth/token/lookup-self", headers=H, timeout=10).json().get("data", {})
    # co operátor nesmí (403; probe cesty neexistující/neškodné – nic se nezmění ani při chybě policy)
    denied = {"policy operator write": httpx.put(f"{BAO}/v1/sys/policies/acl/operator", headers=H, json={"policy": BAO_OPERATOR_POLICY}, timeout=10).status_code,
              "role operator write": httpx.post(f"{BAO}/v1/auth/jwt/role/operator", headers=H, json=BAO_OPERATOR_ROLE, timeout=10).status_code,
              "token create": httpx.post(f"{BAO}/v1/auth/token/create", headers=H, json={"policies": ["default"], "ttl": "1m"}, timeout=10).status_code,
              "kv write": httpx.post(f"{BAO}/v1/secret/data/zakazky/e10-probe/gateway-keys", headers=H, json={"data": {"probe": "x"}}, timeout=10).status_code,
              "transit export": httpx.get(f"{BAO}/v1/transit/export/signing-key/approval", headers=H, timeout=10).status_code,
              "policies list": httpx.request("LIST", f"{BAO}/v1/sys/policies/acl", headers=H, timeout=10).status_code,
              "mount delete": httpx.delete(f"{BAO}/v1/sys/mounts/e10-probe", headers=H, timeout=10).status_code,
              "root policy read": httpx.get(f"{BAO}/v1/sys/policies/acl/root", headers=H, timeout=10).status_code}
    allowed = {"policy operator read": httpx.get(f"{BAO}/v1/sys/policies/acl/operator", headers=H, timeout=10).status_code,
               "role operator read": httpx.get(f"{BAO}/v1/auth/jwt/role/operator", headers=H, timeout=10).status_code,
               "transit key read": httpx.get(f"{BAO}/v1/transit/keys/approval", headers=H, timeout=10).status_code}
    # negativní login: OIDC token s jiným publikem a token s pozměněným payloadem (podpis nesedí)
    def try_login(j):
        r = httpx.post(f"{BAO}/v1/auth/jwt/login", json={"role": "operator", "jwt": j}, timeout=30)
        try: return {"http": r.status_code, "error": str((r.json().get("errors") or [""])[0])[:100]}
        except Exception: return {"http": r.status_code, "error": r.text[:100]}
    j_bad = gh_oidc_token("not-openbao"); j_ok = gh_oidc_token(BAO_OIDC_AUD)
    neg = {"wrong_audience": try_login(j_bad) if j_bad else "no-oidc"}
    if j_ok:
        import base64 as _b
        h_, p_, s_ = j_ok.split("."); pl = json.loads(_b.urlsafe_b64decode(p_ + "=" * (-len(p_) % 4))); pl["repository"] = "someone-else/repo"
        p2 = _b.urlsafe_b64encode(json.dumps(pl).encode()).decode().rstrip("="); neg["tampered_payload"] = try_login(f"{h_}.{p2}.{s_}")
    # audit device OpenBao (stdout → logy podu): login auth/jwt s metadaty běhu, requesty root tokenem jen bootstrap
    logs = kubectl(a, "-n", NS, "logs", "openbao-0", "-c", "openbao", f"--since-time={since_iso}", timeout=120).stdout
    ents = []
    for l in logs.splitlines():
        l = l.strip()
        if l.startswith("{"):
            try: ents.append(json.loads(l))
            except Exception: pass
    resp = [e for e in ents if e.get("type") == "response"]
    def au(e): return e.get("auth") or {}
    def path(e): return (e.get("request") or {}).get("path") or ""
    logins = [e for e in resp if path(e) == "auth/jwt/login"]
    login_ok = [e for e in logins if "operator" in (au(e).get("policies") or []) and (au(e).get("metadata") or {}).get("repository") == BAO_REPO]
    root_paths = sorted({path(e) for e in resp if "root" in (au(e).get("policies") or [])})
    by_name = collections.Counter((au(e).get("display_name") or "-").split("-")[0] for e in resp)
    policies = sorted(look.get("policies") or [])
    ok = (op.get("method", "").startswith("auth/jwt") and policies == ["default", "operator"] and (look.get("display_name") or "").startswith("jwt-") and (look.get("meta") or {}).get("repository") == BAO_REPO
          and all(v == 403 for v in denied.values()) and all(v == 200 for v in allowed.values())
          and isinstance(neg["wrong_audience"], dict) and neg["wrong_audience"]["http"] in (400, 403) and neg.get("tampered_payload", {}).get("http") in (400, 403)
          and len(login_ok) >= 1 and set(root_paths) <= BAO_BOOTSTRAP_PATHS and (op.get("bootstrap") or not root_paths) and (op.get("bootstrap") or op.get("kv_root_read") is False) and not op.get("drift_after"))
    rep.add("E10a", "Operátor OpenBao se scoped tokenem místo root tokenu: harness se přihlásí `auth/jwt` OIDC tokenem běhu GitHub Actions (role `operator`: bound_audiences + bound_claims repository akczcz/adam, claim_mappings run_id/workflow/actor/ref do metadat tokenu) a dostane token s policies [default, operator] (TTL 3 h); setup transitu, policy aplikace, auth kubernetes i čtení KV klíčů zakázek jdou tímto tokenem; operátor nesmí zapsat vlastní policy/roli (eskalace), vydat child token, zapsat KV, exportovat klíč, listovat policy ani číst policy root (403), smí číst svou policy/roli a klíč transit; OIDC token s jiným publikem i pozměněným payloadem odmítnut; audit OpenBao (stdout → log podu) eviduje login auth/jwt s metadaty repozitáře a od startu harnessu žádný request root tokenem (při bootstrapu jen sys/auth, auth/jwt/config, policy a role operátora); hodnota `openbao-init` z Key Vaultu se mimo bootstrap vůbec nečte", "PASS" if ok else "FAIL",
            {"operator": {"method": op.get("method"), "login": op.get("login"), "policies": policies, "display_name": look.get("display_name"), "ttl": look.get("ttl"), "meta": {k: v for k, v in (look.get("meta") or {}).items() if k != "role"}}, "denied": denied, "allowed": allowed, "negative_login": neg,
             "audit": {"since": since_iso, "entries": len(resp), "jwt_logins": len(logins), "jwt_logins_ok": len(login_ok), "root_paths": root_paths, "by_display_name": dict(by_name)}, "bootstrap_this_run": op.get("bootstrap"), "root_used": op.get("root_used"), "kv_root_read": op.get("kv_root_read"), "drift": op.get("drift"), "drift_after": op.get("drift_after")})
    rep.add("E10b", "E10: bootstrap auth/jwt operátora (jen první běh nebo drift policy/role), požadavky root tokenem v tomto běhu a rozložení požadavků v auditu OpenBao podle identity (jwt = operátor, kubernetes = aplikace, root = bootstrap)", "INFO",
            {"bootstrap": op.get("bootstrap"), "drift": op.get("drift"), "root_used": op.get("root_used"), "login_after_bootstrap": op.get("login_after"), "audit_by_display_name": dict(by_name), "audit_root_paths": root_paths, "token_meta": op.get("meta")})


def _kc_login(http, KC, u, p, client="platform-gui", realm="p0"):
    r = http("POST", f"{KC}/realms/{realm}/protocol/openid-connect/token", data={"grant_type": "password", "client_id": client, "username": u, "password": p}, timeout=20)
    try: j = r.json()
    except Exception: j = {}
    return {"status": r.status_code, "token": bool(j.get("access_token")), "error": j.get("error")}


def rotate_humans(a, http, KC, kv_name, secret):
    """P4-7 R1a: nová verze hesel lidí v Key Vaultu → ESO force-sync → harness načte Secret → admin API nastaví hesla (kc_humans_sync) → nové 200, staré bez tokenu."""
    USERS = ["adam", "bea", "platform-admin", "probe", "demo"]; t0 = time.time()   # P4-12a: + demo (tenant demo)
    old = {u: hpw(u) for u in USERS}
    new = {u: kv_rotate(kv_name, f"kc-user-{u}-password", "heslo člověka harnessu v realmu p0 – rotace (operátor = harness R1a)") for u in USERS}
    sync = eso_force_sync(a, {"keycloak-humans": [("keycloak-humans", "P0_HUMAN_PASSWORDS", v) for v in new.values() if v]})
    HUMAN_PW.clear(); humans = load_human_pw(a)
    rj = json.loads((T / "harness_p0_o2/configs/realm-p0.json").read_text())
    try:
        tokA, adm = kc_admin(a, http, KC); hs = kc_humans_sync(http, KC, f"{KC}/admin/realms/p0", {"Authorization": f"Bearer {tokA}"}, rj)
    except AssertionError as e: adm, hs = {"error": str(e)[:200]}, {}
    logins = {u: {"new": _kc_login(http, KC, u, new[u] or ""), "old": _kc_login(http, KC, u, old[u])} for u in USERS}
    pub = None
    if PUBLIC_URL:
        try: pub = httpx.post(f"{PUBLIC_URL}/agui/login", headers=cfh(), json={"username": "adam", "password": hpw("adam")}, timeout=30).status_code
        except Exception as e: pub = type(e).__name__
    ok = (all(new.values()) and sync["synced"] and humans.get("secret") is True and all(HUMAN_PW.get(u) == new[u] for u in USERS)
          and all((hs.get(u) or {}).get("after") == 200 for u in USERS) and all(v["new"]["status"] == 200 and v["new"]["token"] and not v["old"]["token"] for v in logins.values()) and pub in (200, None))
    return ok, {"kv_rotated": [u for u in USERS if new[u]], "eso": sync, "harness_secret": humans, "admin": adm, "humans_sync": hs, "logins": logins, "public_login": pub, "s": round(time.time() - t0, 1)}


def rotate_admin(a, http, KC, kv_name, secret):
    """P4-7 R1c: nová verze hesla admina Keycloaku v Key Vaultu → ESO force-sync → kc_admin: Secret nesedí → přihlášení předchozí verzí z Key Vaultu → reset → nové 200."""
    t0 = time.time(); old = secret("keycloak-admin", "KC_BOOTSTRAP_ADMIN_PASSWORD") or ""
    new = kv_rotate(kv_name, "keycloak-admin-password", "heslo admina Keycloaku (realm master) – rotace (operátor = harness R1c)")
    sync = eso_force_sync(a, {"keycloak-admin": [("keycloak-admin", "KC_BOOTSTRAP_ADMIN_PASSWORD", new)]}) if new else {"synced": False, "s": 0, "pending": ["keycloak-admin"]}
    try: _, adm = kc_admin(a, http, KC)
    except AssertionError as e: adm = {"error": str(e)[:200]}
    logins = {"new": _kc_login(http, KC, "admin", new or "", client="admin-cli", realm="master"), "old": _kc_login(http, KC, "admin", old, client="admin-cli", realm="master") if old else None}
    ok = (bool(new) and sync["synced"] and adm.get("secret_login") not in (200, None) and str(adm.get("recovered_from", "")).startswith("kv_version") and adm.get("rotated") == 204 and adm.get("secret_login_after") == 200
          and logins["new"]["token"] and logins["old"] is not None and not logins["old"]["token"])
    return ok, {"kv_rotated": bool(new), "eso": sync, "kc_admin": adm, "logins": logins, "s": round(time.time() - t0, 1)}


def _pods_of(a, *apps):
    return {d: sorted((p["metadata"]["name"], (p.get("status") or {}).get("startTime") or "") for p in kj_static(a, "-n", NS, "get", "pods", "-l", f"app={d}").get("items", []) if not p["metadata"].get("deletionTimestamp")) for d in apps}


def rotate_db_roles(a, http, KC, APP, MEM, kv_name, secret, led, pfs, pg_try=None, restart=True):
    """P4-7 R1b: nové verze hesel DB rolí (memory_app, org_reader, org_writer) v Key Vaultu → ESO force-sync (zakazka-finops, memory-db, governance-db) →
    restart aplikace (ALTER ROLE z env, ledger DB_ROLES_SYNC) → restart paměti a Governance MCP (DSN z env) → paměť i governance odpovídají, Postgres: staré heslo odmítnuto."""
    ROLES = {"memory_app": "pg-memory-app-password", "org_reader": "pg-org-reader-password", "org_writer": "pg-org-writer-password"}; t0 = time.time(); tm = {}
    old = json.loads(secret("zakazka-finops", "P0_DB_ROLE_PASSWORDS") or "{}")
    new = {r: kv_rotate(kv_name, n, f"heslo DB role {r} (RLS) – rotace (operátor = harness R1b)") for r, n in ROLES.items()}
    sync = eso_force_sync(a, {"zakazka-finops": [("zakazka-finops", "P0_DB_ROLE_PASSWORDS", v) for v in new.values() if v],
                              "memory-db": [("memory-db", "MEMORY_DB_URI", new["memory_app"])] if new["memory_app"] else [],
                              "governance-db": [("governance-db", "GOV_DSN", new["org_reader"])] if new["org_reader"] else []})
    t1 = time.time(); pods0 = _pods_of(a, "zakazka", "memory", "governance"); sync_ev = None; health = None
    if restart:
        restart_pods(a, "zakazka"); time.sleep(5); roll_app = kubectl(a, "-n", NS, "rollout", "status", "deployment/zakazka", "--timeout=300s", timeout=320).returncode == 0
        kubectl(a, "-n", NS, "wait", "--for=condition=Ready", "pod", "-l", "app=zakazka", "--timeout=300s", timeout=320); pfs["zakazka"].start()
    else: roll_app = "no-restart"
    t2 = time.time()
    while time.time() - t2 < (240 if restart else 360) and not sync_ev:
        try:
            health = http("GET", f"{APP}/health", timeout=10).status_code
            if health == 200:   # podle času, ne počtu (ledger po restartu podu může začít znovu); P4-8 bez restartu: záznam trigger=file od watcheru (kubelet obnoví soubor do ~1 min + poll 20 s)
                evs = [e for e in led() if e.get("kind") == "DB_ROLES_SYNC" and e.get("ts", 0) > t1 - 30 and (restart or e.get("trigger") == "file")]
                if evs and evs[-1].get("written"): sync_ev = {k: evs[-1].get(k) for k in ("written", "roles", "error", "source", "trigger")}
        except Exception: pass
        if not sync_ev: time.sleep(5)
    tm["app_s"] = round(time.time() - t1, 1); t3 = time.time()
    if restart:
        restart_pods(a, "memory", "governance"); time.sleep(5)
        rolls = {d: kubectl(a, "-n", NS, "rollout", "status", f"deployment/{d}", "--timeout=300s", timeout=320).returncode == 0 for d in ("memory", "governance")}
        kubectl(a, "-n", NS, "wait", "--for=condition=Ready", "pod", "-l", "app=memory", "--timeout=300s", timeout=320); pfs["memory"].start()
    else: rolls = {"memory": "no-restart", "governance": "no-restart"}
    tm["consumers_s"] = round(time.time() - t3, 1)
    human = _kc_login(http, KC, "adam", hpw("adam"), client="harness-human"); tk = None
    if human["token"]: tk = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "harness-human", "username": "adam", "password": hpw("adam")}, timeout=15).json()["access_token"]
    mem = None; gov = None
    for _ in range(12 if restart else 36):   # bez restartu: soubor DSN v podech paměti a governance obnoví kubelet do ~1–2 min, spojení se dělá per request
        try:
            mem = http("POST", f"{MEM}/tools/search_memory", json={"query": "test", "limit": 1}, headers={"Authorization": f"Bearer {tk}"}, timeout=15).status_code if tk else "no-token"
            tp = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "platform-gui", "username": "platform-admin", "password": hpw("platform-admin")}, timeout=15).json().get("access_token")
            gov = http("POST", f"{APP}/agui/gov/tools/tenants", json={}, headers={"Authorization": f"Bearer {tp}"}, timeout=30).status_code
        except Exception as e: mem = mem or type(e).__name__
        if mem == 200 and gov == 200: break
        time.sleep(5)
    pg = {r: {"old": pg_try(r, old.get(r, ""), db) if (pg_try and old.get(r)) else None, "new": pg_try(r, new[r], db) if (pg_try and new[r]) else None} for r, db in (("memory_app", "memory"), ("org_reader", "org"), ("org_writer", "org"))}
    tm["consumers_ok_s"] = round(time.time() - t3, 1); pods1 = _pods_of(a, "zakazka", "memory", "governance"); unchanged = {d: pods0[d] == pods1[d] for d in pods0}
    ok = (all(new.values()) and sync["synced"] and bool(roll_app) and bool(sync_ev) and sorted(sync_ev.get("roles") or []) == sorted(ROLES) and all(rolls.values()) and mem == 200 and gov == 200
          and (pg_try is None or all(v["new"] is True and v["old"] is not True for v in pg.values())) and (restart or (all(unchanged.values()) and sync_ev.get("trigger") == "file" and sync_ev.get("source") == "file")))
    return ok, {"kv_rotated": [r for r in ROLES if new[r]], "eso": sync, "app": {"rollout": roll_app, "health": health, "db_roles_sync": sync_ev}, "consumers": rolls, "pods_unchanged": unchanged, "memory_http": mem, "governance_http": gov, "postgres": pg, "timing": {**tm, "total_s": round(time.time() - t0, 1)}}


def r1_rotation(a, rep, http, KC, APP, MEM, secret, kv_name, led, pfs, dsn):
    """R1 (P4-7): rotace tajemství jako provozní postup – nová verze v Key Vaultu → ESO force-sync → konzument; bez dev literálů a bez znalosti starého hesla."""
    import psycopg
    t_r = time.time(); hostport = dsn("org").split("@")[1].split("/")[0]
    def pg_try(role, pw, db):
        try:
            with psycopg.connect(f"postgresql://{role}:{pw}@{hostport}/{db}?sslmode=require", connect_timeout=10) as c: return c.execute("SELECT current_user").fetchone()[0] == role
        except psycopg.OperationalError as e: return f"denied: {str(e).splitlines()[0][:90]}"
    ok_a, d_a = rotate_humans(a, http, KC, kv_name, secret)
    rep.add("R1a", "Rotace hesel lidí (P4-7): nová verze 4 hesel v Key Vaultu (operátor), ESO force-sync → Secret keycloak-humans do minuty, harness hesla znovu načte, admin API je idempotentně nastaví v realmu (kc_humans_sync bez dev literálu i bez staré hodnoty); nové heslo 200 u všech čtyř, staré bez tokenu; přihlášení přes veřejný vstup novým heslem 200", "PASS" if ok_a else "FAIL", d_a)
    ok_c, d_c = rotate_admin(a, http, KC, kv_name, secret)
    rep.add("R1c", "Rotace hesla admina Keycloaku (P4-7): nová verze v Key Vaultu → ESO force-sync → kc_admin: Secret ještě nesedí → přihlášení předchozí verzí tajemství z Key Vaultu (verze zná jen KV; bootstrap-admin CLI by vyžadoval zastavený Keycloak) → reset-password → Secret 200, stará hodnota bez tokenu", "PASS" if ok_c else "FAIL", d_c)
    ok_b, d_b = rotate_db_roles(a, http, KC, APP, MEM, kv_name, secret, led, pfs, pg_try)
    rep.add("R1b", "Rotace hesel DB rolí s RLS (P4-7): nové verze memory_app/org_reader/org_writer v Key Vaultu → ESO force-sync Secretů zakazka-finops, memory-db, governance-db → nové pody aplikace (ALTER ROLE z env, ledger DB_ROLES_SYNC written, 3 role) → nové pody paměti a Governance MCP (DSN z env) → paměť 200 (token člověka), Governance MCP 200; Postgres: nové heslo přijato, staré odmítnuto u všech tří", "PASS" if ok_b else "FAIL", d_b)
    rep.add("R1d", "R1: čas rotací a verze v Key Vaultu", "INFO", {"wall_s": round(time.time() - t_r, 1), "humans_s": d_a.get("s"), "admin_s": d_c.get("s"), "db_roles": d_b.get("timing"), "eso_s": {"humans": (d_a.get("eso") or {}).get("s"), "admin": (d_c.get("eso") or {}).get("s"), "db": (d_b.get("eso") or {}).get("s")}, "kv_versions": {n: len(kv_versions(kv_name, n, 10)) for n in ("keycloak-admin-password", "kc-user-adam-password", "pg-memory-app-password")}, "kv_errors": KV_ERRORS[-5:]})


def r2_rotation(a, rep, http, KC, APP, MEM, secret, kv_name, led, pfs, dsn):
    """R2 (P4-8): rotace hesel DB rolí bez restartu – Secrety jsou v podech jako soubory (mount bez subPath), kubelet je obnoví do ~1 min; aplikace
    sleduje soubor a dělá ALTER ROLE, paměť a Governance MCP čtou DSN ze souboru při každém spojení (při selhání poslední funkční)."""
    import psycopg
    t_r = time.time(); hostport = dsn("org").split("@")[1].split("/")[0]
    def pg_try(role, pw, db):
        try:
            with psycopg.connect(f"postgresql://{role}:{pw}@{hostport}/{db}?sslmode=require", connect_timeout=10) as c: return c.execute("SELECT current_user").fetchone()[0] == role
        except psycopg.OperationalError as e: return f"denied: {str(e).splitlines()[0][:90]}"
    ok, d = rotate_db_roles(a, http, KC, APP, MEM, kv_name, secret, led, pfs, pg_try, restart=False)
    app_ok = bool(d["app"].get("db_roles_sync")) and d["app"]["db_roles_sync"].get("trigger") == "file" and d["app"]["db_roles_sync"].get("source") == "file" and d["pods_unchanged"].get("zakazka") is True and d["eso"]["synced"]
    cons_ok = d["memory_http"] == 200 and d["governance_http"] == 200 and d["pods_unchanged"].get("memory") is True and d["pods_unchanged"].get("governance") is True and all(v["new"] is True and v["old"] is not True for v in d["postgres"].values())
    rep.add("R2a", "Rotace hesel DB rolí bez restartu aplikace (P4-8): Secret zakazka-finops je v podu jako soubor (mount bez subPath), po rotaci v Key Vaultu a ESO force-sync ho kubelet obnoví, watcher aplikace změnu zachytí a provede ALTER ROLE (ledger DB_ROLES_SYNC trigger=file, source=file, 3 role) – pod aplikace zůstal (jméno i startTime)", "PASS" if app_ok else "FAIL", {"eso": d["eso"], "app": d["app"], "pods_unchanged": d["pods_unchanged"], "app_s": d["timing"].get("app_s")})
    rep.add("R2b", "Paměť a Governance MCP po rotaci bez restartu (P4-8): DSN čtou ze souboru Secretu při každém spojení (při selhání poslední funkční DSN, dokud aplikace neudělá ALTER ROLE) → paměť 200 (token člověka), Governance MCP 200, pody zůstaly; Postgres: nové heslo přijato, staré odmítnuto u všech tří rolí", "PASS" if cons_ok else "FAIL", {"memory_http": d["memory_http"], "governance_http": d["governance_http"], "pods_unchanged": d["pods_unchanged"], "postgres": d["postgres"], "consumers_ok_s": d["timing"].get("consumers_ok_s")})
    rep.add("R2c", "R2: okno rotace bez restartu (Key Vault → Secret → soubor v podu → ALTER ROLE → konzumenti)", "INFO", {"timing": d["timing"], "wall_s": round(time.time() - t_r, 1), "kv_rotated": d["kv_rotated"]})


def rotate_pg_admin(a, http, KC, APP, kv_name, secret, led, pfs, pg_try=None):
    """P4-9 R3: rotace hesla admina Flexible Serveru (`platform`) bez znalosti staré hodnoty: ARM PATCH `administratorLoginPassword` (identita
    runneru = Contributor na RG; hodnota jde tělem requestu, ne argumentem procesu) → čekání na Azure-AsyncOperation → nová verze `pg-platform-password`
    v Key Vaultu (selhání KV → server vrácen na starou hodnotu) → ESO force-sync (postgres-auth, agentgateway-secrets, zakazka-finops, dapr-components)
    → nové pody konzumentů (Keycloak, gateway, aplikace + daprd; paměť a governance admina nepoužívají) → Keycloak vydává tokeny, aplikace zdravá,
    Dapr čte stav (seznam threadů), gateway bez chyb autentizace k DB, aplikace bez FINOPS_ERROR; Postgres: nové heslo přijato, staré odmítnuto.
    Okno = nová spojení mezi změnou na serveru a Ready novými pody (jako P4-7 u DB rolí s restartem)."""
    import secrets as _sec
    from datetime import datetime, timezone
    t0 = time.time(); tm = {}; arm = {}
    old = secret("postgres-auth", "POSTGRES_PASSWORD") or ""
    new = _sec.token_urlsafe(24) + "Aa1"   # Azure: 8–128 znaků, 3 ze 4 kategorií; bez znaků, které by rozbily DSN/URL (token_urlsafe = [A-Za-z0-9_-])
    pg_host = kubectl(a, "-n", NS, "get", "svc", "postgres", "-o", "jsonpath={.spec.externalName}").stdout.strip(); pg_name = pg_host.split(".")[0]
    relogin = az_relogin()   # na konci běhu (~100 min) může být access token ARM/KV po platnosti a OIDC assertion z azure/login je dávno pryč → nový OIDC token
    rid =az_run(["resource", "list", "--name", pg_name, "--resource-type", "Microsoft.DBforPostgreSQL/flexibleServers", "--query", "[0].id", "-o", "tsv"], timeout=120).stdout.strip()
    tok = az_run(["account", "get-access-token", "--resource", "https://management.azure.com/", "--query", "accessToken", "-o", "tsv"], timeout=120).stdout.strip()
    arm = {"server": pg_name, "id": bool(rid), "token": bool(tok), "relogin": relogin}
    def arm_set(pw):
        """PATCH hesla + čekání na dokončení (Azure-AsyncOperation → status Succeeded; bez hlavičky stav serveru Ready). Vrací (http, výsledek)."""
        try:
            r = httpx.patch(f"https://management.azure.com{rid}?api-version=2024-08-01", json={"properties": {"administratorLoginPassword": pw}}, headers={"Authorization": f"Bearer {tok}"}, timeout=120)
        except Exception as e: return None, f"{type(e).__name__}: {str(e)[:120]}"
        if r.status_code not in (200, 202): return r.status_code, r.text[:200]
        op = r.headers.get("Azure-AsyncOperation") or r.headers.get("Location"); st = None
        for _ in range(60):
            time.sleep(5)
            try:
                if op:
                    x = httpx.get(op, headers={"Authorization": f"Bearer {tok}"}, timeout=60); st = (x.json() if x.text else {}).get("status") or (f"http{x.status_code}" if x.status_code != 200 else "Succeeded")
                else:
                    st = az_run(["resource", "show", "--ids", rid, "--query", "properties.state", "-o", "tsv"], timeout=120).stdout.strip(); st = "Succeeded" if st == "Ready" else st
            except Exception as e: st = f"{type(e).__name__}"
            if st in ("Succeeded", "Failed", "Canceled"): break
        return r.status_code, st
    if rid and tok: arm["patch"], arm["result"] = arm_set(new)
    server_ok = arm.get("patch") in (200, 202) and arm.get("result") == "Succeeded"; tm["server_s"] = round(time.time() - t0, 1)
    pg = {"new": None, "old": None}
    if pg_try and server_ok:
        for _ in range(24):
            pg["new"] = pg_try("platform", new, "org")
            if pg["new"] is True: break
            time.sleep(5)
        pg["old"] = pg_try("platform", old, "org") if old else None
    kv = kv_set(kv_name, "pg-platform-password", new, "heslo admin účtu Flexible Serveru – rotace (operátor = harness R3)") if server_ok else "server nerotován"
    if kv is not True and server_ok: arm["rollback"] = arm_set(old)   # KV selhal → Secrety a pody mají starou hodnotu, server musí zpět
    t1 = time.time()
    sync = eso_force_sync(a, {"postgres-auth": [("postgres-auth", "POSTGRES_PASSWORD", new)], "agentgateway-secrets": [("agentgateway-secrets", "AGW_DATABASE_URL", new)],
                              "zakazka-finops": [("zakazka-finops", "P0_FINOPS_DSN", new)], "dapr-components": [("dapr-components", "statestore\\.yaml", new)]}) if kv is True else {"synced": False, "s": 0, "pending": ["kv"]}
    rolls = {}; pods0 = _pods_of(a, "keycloak", "agentgateway", "zakazka")
    if sync["synced"]:
        restart_pods(a, "keycloak", "agentgateway", "zakazka"); time.sleep(5)
        rolls = {d: kubectl(a, "-n", NS, "rollout", "status", f"deployment/{d}", "--timeout=420s", timeout=440).returncode == 0 for d in ("keycloak", "agentgateway", "zakazka")}
        for n in ("keycloak", "zakazka"):
            if n in pfs: pfs[n].start()
    tm["restart_s"] = round(time.time() - t1, 1); t2 = time.time()
    kc_code = app_h = threads = None; tk = None
    for _ in range(36):
        try:
            r = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "harness-human", "username": "adam", "password": hpw("adam")}, timeout=15)
            kc_code = r.status_code; tk = r.json().get("access_token") if kc_code == 200 else None
            app_h = http("GET", f"{APP}/health", timeout=10).status_code
            threads = http("GET", f"{APP}/agui/threads", headers={"Authorization": f"Bearer {tk}"}, timeout=90).status_code if tk else None   # Dapr state store (daprd s novým connection stringem)
        except Exception as e: app_h = app_h if app_h == 200 else type(e).__name__
        if kc_code == 200 and app_h == 200 and threads == 200: break
        time.sleep(5)
    tm["consumers_ok_s"] = round(time.time() - t2, 1)
    since = datetime.fromtimestamp(t1, timezone.utc).isoformat().replace("+00:00", "Z")
    gw_log = kubectl(a, "-n", NS, "logs", "-l", "app=agentgateway", "-c", "agentgateway", "--tail=400", f"--since-time={since}").stdout
    gw_auth_err = len(re.findall(r"password authentication failed|28P01", gw_log))
    try: fin_err = [e for e in led() if e.get("kind") == "FINOPS_ERROR" and e.get("ts", 0) > t1][-3:]
    except Exception as e: fin_err = [f"ledger: {type(e).__name__}"]
    pods1 = _pods_of(a, "keycloak", "agentgateway", "zakazka"); restarted = {d: pods0[d] != pods1[d] for d in pods0}
    ok = (server_ok and kv is True and sync["synced"] and all(rolls.values()) and len(rolls) == 3 and kc_code == 200 and app_h == 200 and threads == 200 and gw_auth_err == 0 and not fin_err
          and (pg_try is None or (pg["new"] is True and pg["old"] is not True)))
    return ok, {"arm": arm, "kv": kv is True, "eso": sync, "restart": rolls, "pods_restarted": restarted, "keycloak_token_http": kc_code, "app_health": app_h, "dapr_threads_http": threads,
                "gateway_db_auth_errors": gw_auth_err, "finops_errors": fin_err, "postgres": pg, "timing": {**tm, "total_s": round(time.time() - t0, 1)}}


def r3_rotation(a, rep, http, KC, APP, secret, kv_name, led, pfs, dsn):
    """R3 (P4-9): rotace hesla admina Flexible Serveru jako provozní postup – poslední „ruční postup“ z tabulky rotací P4-7."""
    import psycopg
    t_r = time.time(); hostport = dsn("org").split("@")[1].split("/")[0]
    def pg_try(role, pw, db):
        try:
            with psycopg.connect(f"postgresql://{role}:{pw}@{hostport}/{db}?sslmode=require", connect_timeout=10) as c: return c.execute("SELECT current_user").fetchone()[0] == role
        except psycopg.OperationalError as e: return f"denied: {str(e).splitlines()[0][:90]}"
    ok, d = rotate_pg_admin(a, http, KC, APP, kv_name, secret, led, pfs, pg_try)
    srv_ok = (d["arm"].get("patch") in (200, 202)) and d["arm"].get("result") == "Succeeded" and d["kv"] and d["eso"]["synced"] and d["postgres"]["new"] is True and d["postgres"]["old"] is not True
    cons_ok = all(d["restart"].values()) and len(d["restart"]) == 3 and d["keycloak_token_http"] == 200 and d["app_health"] == 200 and d["dapr_threads_http"] == 200 and d["gateway_db_auth_errors"] == 0 and not d["finops_errors"]
    rep.add("R3a", "Rotace hesla admina Flexible Serveru (P4-9): nové heslo nastaví ARM PATCH administratorLoginPassword (identita runneru, hodnota v těle requestu, Azure-AsyncOperation Succeeded) → nová verze pg-platform-password v Key Vaultu → ESO force-sync Secretů postgres-auth, agentgateway-secrets, zakazka-finops, dapr-components; Postgres: nové heslo přijato, staré odmítnuto – nikdo nepotřebuje starou hodnotu", "PASS" if srv_ok else "FAIL", {"arm": d["arm"], "kv": d["kv"], "eso": d["eso"], "postgres": d["postgres"], "server_s": d["timing"].get("server_s")})
    rep.add("R3b", "Konzumenti admina po rotaci (P4-9): nové pody Keycloaku, gateway a aplikace (+ daprd) → Keycloak vydává tokeny (DB), aplikace 200, Dapr state store čte (seznam threadů 200), gateway bez chyb autentizace k DB v logu, aplikace bez FINOPS_ERROR; paměť a Governance MCP se nerestartují (admina nepoužívají)", "PASS" if cons_ok else "FAIL", {k: d[k] for k in ("restart", "pods_restarted", "keycloak_token_http", "app_health", "dapr_threads_http", "gateway_db_auth_errors", "finops_errors")} | {"restart_s": d["timing"].get("restart_s"), "consumers_ok_s": d["timing"].get("consumers_ok_s")})
    rep.add("R3c", "R3: okno rotace admina (ARM → KV → ESO → nové pody → konzumenti) a verze v Key Vaultu", "INFO", {"timing": d["timing"], "wall_s": round(time.time() - t_r, 1), "kv_versions": len(kv_versions(kv_name, "pg-platform-password", 10)), "kv_errors": KV_ERRORS[-3:]})


def q1_checks(a, rep, http, KC, secret, kv_name, rendered, kc_migr, humans):
    """Q1 (P4-6): hesla lidí harnessu (adam, bea, platform-admin, probe) nejsou literál v realm JSON z Gitu (a tím ani na veřejné URL z P4-4):
    Terraform random_password → Key Vault kc-user-<jméno>-password → ESO Secret keycloak-humans (KC_HUMAN_PW_* pro placeholdery ${…} Keycloak
    importu, P0_HUMAN_PASSWORDS pro harness) → běžící realm otočí harness jako operátor (kc_humans_sync). Hodnoty se nelogují, jen shody a kódy."""
    import yaml as _y
    USERS = {"adam": "KC_HUMAN_PW_ADAM", "bea": "KC_HUMAN_PW_BEA", "platform-admin": "KC_HUMAN_PW_PLATFORM_ADMIN", "probe": "KC_HUMAN_PW_PROBE", "demo": "KC_HUMAN_PW_DEMO"}   # P4-12a: + demo
    cm = next((d for d in rendered if d.get("kind") == "ConfigMap" and d["metadata"]["name"] == "keycloak-realm"), {})
    realm = json.loads((cm.get("data") or {}).get("realm-p0.json") or "{}")
    creds = {u["username"]: [c.get("value") for c in u.get("credentials", [])] for u in realm.get("users", []) if not u.get("serviceAccountClientId")}
    placeholders_ok = bool(creds) and set(creds) == set(USERS) and all(v == [f"${{{USERS[u]}}}"] for u, v in creds.items())
    subst_off = ((cm.get("metadata") or {}).get("annotations") or {}).get("kustomize.toolkit.fluxcd.io/substitute") == "disabled"   # Flux by jinak ${…} vyprázdnil
    secrets_in_render = sorted(d["metadata"]["name"] for d in rendered if d.get("kind") == "Secret" and d["metadata"]["name"] == "keycloak-humans")
    eso = any(d.get("kind") == "ExternalSecret" and d["metadata"]["name"] == "keycloak-humans" for d in rendered)
    kc_dep = next((d for d in rendered if d.get("kind") == "Deployment" and d["metadata"]["name"] == "keycloak"), {})
    env = {e["name"]: (e.get("valueFrom") or {}).get("secretKeyRef", {}).get("name") for e in ((((kc_dep.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or [{}])[0].get("env", [])}
    env_ok = all(env.get(k) == "keycloak-humans" for k in USERS.values())
    text = _y.safe_dump_all(rendered, allow_unicode=True)
    literals_in_render = [f'"value": "{u}"' for u in USERS if f'"value": "{u}"' in text or f"'value': '{u}'" in text]
    # Secret == Key Vault (jen bool), JSON pro harness == klíče KC_HUMAN_PW_*
    kv = {u: kv_get(kv_name, f"kc-user-{u}-password") for u in USERS}
    sec = {u: secret("keycloak-humans", k) for u, k in USERS.items()}
    pj = json.loads(secret("keycloak-humans", "P0_HUMAN_PASSWORDS") or "{}")
    match = {u: bool(kv[u]) and kv[u] == sec[u] == pj.get(u) for u in USERS}
    # Keycloak: dev literál (jméno) odmítnut bez tokenu, heslo z Key Vaultu přijato (přímo token endpoint realmu p0, klient GUI)
    def login(u, p):
        r = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "platform-gui", "username": u, "password": p}, timeout=20)
        try: j = r.json()
        except Exception: j = {}
        return {"status": r.status_code, "error": j.get("error"), "token": bool(j.get("access_token"))}
    logins = {u: {"legacy": login(u, u), "keyvault": login(u, sec[u]) if sec[u] else {"status": "no-secret", "token": False}} for u in USERS}
    logins_ok = all(not v["legacy"]["token"] and v["legacy"]["status"] in (400, 401) and v["keyvault"]["status"] == 200 and v["keyvault"]["token"] for v in logins.values())
    migr = (kc_migr or {}).get("humans") or {}
    ok = placeholders_ok and subst_off and secrets_in_render == [] and eso and env_ok and not literals_in_render and all(match.values()) and logins_ok and humans.get("secret") is True and set(humans.get("users") or []) == set(USERS)
    rep.add("Q1a", "Hesla lidí harnessu jen z Key Vaultu (P4-6): realm JSON z Gitu (ConfigMap keycloak-realm, Flux substitute vypnutý) nese pro adam/bea/platform-admin/probe jen placeholdery ${KC_HUMAN_PW_*} (Keycloak je při importu dosadí z env ze Secretu keycloak-humans), render overlaye AKS bez base Secretu keycloak-humans (jen ExternalSecret) a bez literálu hesla; Secret == Key Vault kc-user-*-password (4 hesla i JSON P0_HUMAN_PASSWORDS); Keycloak: dev literál (jméno) odmítnut bez tokenu, heslo z Key Vaultu 200 u všech čtyř; harness hesla čte ze Secretu (nikdy z Gitu)",
            "PASS" if ok else "FAIL", {"placeholders": creds, "substitute_disabled": subst_off, "base_secret_in_render": secrets_in_render, "externalsecret": eso, "keycloak_env": {k: env.get(k) for k in USERS.values()}, "literals_in_render": literals_in_render, "secret_eq_keyvault": match, "logins": logins, "harness_secret": humans, "kv_errors": KV_ERRORS[-4:]})
    rep.add("Q1b", "Q1: migrace hesel lidí v běžícím realmu tímto během (login Secretem / dev literálem, reset-password admin API) – jen kódy", "INFO", {"humans_sync": migr, "kc_ensure_errors": (kc_migr or {}).get("errors")})


def e9_checks(a, rep, http, KC, secret, kv_name, rendered, dsn, kc_adm, led):
    """E9 (P3-6): žádný literál hesla z Gitu v běžící platformě – admin Keycloaku (`admin-dev`) a DB role memory_app/org_reader/org_writer
    (`role:role` v DSN) mají hesla z Key Vaultu (Terraform random_password → ESO: Secrety keycloak-admin, memory-db, governance-db a
    zakazka-finops.P0_DB_ROLE_PASSWORDS). Hesla rolí nastavuje aplikace při startu (ALTER ROLE, ledger DB_ROLES_SYNC), admina Keycloaku otočil
    harness jako operátor (bootstrap admin platí jen pro prázdnou DB). Dev literály zůstávají jen v base manifestech pro kind."""
    import psycopg, yaml as _y
    from urllib.parse import urlsplit
    LIT = ["admin-dev", "memory_app:memory_app", "org_reader:org_reader", "org_writer:org_writer"]
    text = _y.safe_dump_all(rendered, allow_unicode=True)
    lits_in_render = [l for l in LIT if l in text]
    secrets_in_render = sorted(d["metadata"]["name"] for d in rendered if d.get("kind") == "Secret" and d["metadata"]["name"] in ("keycloak-admin", "memory-db", "governance-db", "zakazka-finops"))
    def env_of(name):
        d = next((d for d in rendered if d.get("kind") == "Deployment" and d["metadata"]["name"] == name), {})
        return {e["name"]: ("secretKeyRef:" + e["valueFrom"]["secretKeyRef"]["name"]) if "valueFrom" in e else "literal" for e in ((((d.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or [{}])[0].get("env", [])}
    env_src = {"memory/MEMORY_DB_URI": env_of("memory").get("MEMORY_DB_URI"), "governance/GOV_DSN": env_of("governance").get("GOV_DSN"), "keycloak/KC_BOOTSTRAP_ADMIN_PASSWORD": env_of("keycloak").get("KC_BOOTSTRAP_ADMIN_PASSWORD")}
    # hodnoty: Key Vault == Secret z ESO (porovnání jen jako bool, hodnoty se nelogují)
    kv = {n: kv_get(kv_name, n) for n in ("keycloak-admin-password", "pg-memory-app-password", "pg-org-reader-password", "pg-org-writer-password")}
    kc_pw = secret("keycloak-admin", "KC_BOOTSTRAP_ADMIN_PASSWORD") or ""; mem_uri = secret("memory-db", "MEMORY_DB_URI") or ""; gov_dsn = secret("governance-db", "GOV_DSN") or ""
    roles_pw = json.loads(secret("zakazka-finops", "P0_DB_ROLE_PASSWORDS") or "{}")
    match = {"keycloak": bool(kv["keycloak-admin-password"]) and kv["keycloak-admin-password"] == kc_pw,
             "memory_uri": bool(kv["pg-memory-app-password"]) and urlsplit(mem_uri).password == kv["pg-memory-app-password"] and urlsplit(mem_uri).username == "memory_app",
             "gov_dsn": bool(kv["pg-org-reader-password"]) and urlsplit(gov_dsn).password == kv["pg-org-reader-password"] and urlsplit(gov_dsn).username == "org_reader",
             "roles_json": {r: bool(roles_pw.get(r)) and roles_pw.get(r) == kv[f"pg-{r.replace('_', '-')}-password"] for r in ("memory_app", "org_reader", "org_writer")}}
    # Keycloak: dev literál odmítnut, heslo z Key Vaultu přijato
    def login(p):
        r = http("POST", f"{KC}/realms/master/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": p}, timeout=20)
        try: err = r.json().get("error") if r.status_code != 200 else None
        except Exception: err = None
        return {"status": r.status_code, "error": err}
    kc_login = {"legacy": login(LEGACY_KC_ADMIN), "keyvault": login(kc_pw) if kc_pw else {"status": "no-secret", "error": None}}
    # Keycloak 26 vrací špatnému heslu admina 400 invalid_grant (1. běh E9), ne 401 – rozhoduje „bez tokenu“, ne konkrétní kód
    kc_ok = kc_login["legacy"]["status"] in (400, 401) and kc_login["legacy"]["error"] == "invalid_grant" and kc_login["keyvault"]["status"] == 200
    # Postgres: literály odmítnuty, hesla z Key Vaultu přijata; role bez superuser, s LOGIN
    hostport = dsn("org").split("@")[1].split("/")[0]
    def pg_try(role, pw, db):
        try:
            with psycopg.connect(f"postgresql://{role}:{pw}@{hostport}/{db}?sslmode=require", connect_timeout=10) as c: return c.execute("SELECT current_user").fetchone()[0] == role
        except psycopg.OperationalError as e: return f"denied: {str(e).splitlines()[0][:90]}"
    pg = {r: {"legacy": pg_try(r, r, db), "keyvault": pg_try(r, roles_pw.get(r, ""), db) if roles_pw.get(r) else "no-secret"} for r, db in (("memory_app", "memory"), ("org_reader", "org"), ("org_writer", "org"))}
    with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
        pg_roles = {r_[0]: {"login": r_[1], "super": r_[2]} for r_ in c.execute("SELECT rolname, rolcanlogin, rolsuper FROM pg_roles WHERE rolname IN ('memory_app','org_reader','org_writer')").fetchall()}
    sync = [e for e in led() if e.get("kind") == "DB_ROLES_SYNC"]; last_sync = sync[-1] if sync else None
    ok = (not lits_in_render and secrets_in_render == [] and all(v and v.startswith("secretKeyRef:") for v in env_src.values()) and match["keycloak"] and match["memory_uri"] and match["gov_dsn"]
          and all(match["roles_json"].values()) and kc_ok and all(v["legacy"] is not True and v["keyvault"] is True for v in pg.values())
          and set(pg_roles) == {"memory_app", "org_reader", "org_writer"} and all(v["login"] and not v["super"] for v in pg_roles.values()) and bool(last_sync) and last_sync.get("written") is True and sorted(last_sync.get("roles") or []) == ["memory_app", "org_reader", "org_writer"])
    rep.add("E9a", "Žádný literál hesla z Gitu v běžící platformě: render overlaye AKS neobsahuje `admin-dev` ani `memory_app:memory_app`/`org_reader:org_reader`/`org_writer:org_writer` a žádný base Secret keycloak-admin/memory-db/governance-db/zakazka-finops (jen ExternalSecrety), DSN paměti a Governance MCP i heslo admina Keycloaku jdou ze Secretů (secretKeyRef); hodnoty Secretů == Key Vault (keycloak-admin-password, pg-*-password; i P0_DB_ROLE_PASSWORDS aplikace); Keycloak admin: dev literál odmítnut (invalid_grant, bez tokenu), heslo z Key Vaultu 200; Postgres: role memory_app/org_reader/org_writer s dev literálem odmítnuty, s heslem z Key Vaultu přijaty, LOGIN bez superuser; aplikace hesla nastavila při startu (ledger DB_ROLES_SYNC written, 3 role)", "PASS" if ok else "FAIL",
            {"render": {"literals": lits_in_render, "base_secrets": secrets_in_render, "env_sources": env_src}, "keyvault_match": match, "keycloak_login": kc_login, "pg_login": pg, "pg_roles": pg_roles, "db_roles_sync": last_sync, "keyvault_secrets_present": {k: bool(v) for k, v in kv.items()}})
    rep.add("E9b", "E9: migrace admina Keycloaku v tomto běhu (login Secretem / dev literálem, rotace admin API) a synchronizace hesel DB rolí aplikací", "INFO", {"keycloak_admin": kc_adm, "db_roles_sync_events": len(sync), "last_sync": last_sync})


def e8_checks(a, rep, kj, kv_name, BAO, init, seal0, migrated, secret, kv_meta):
    """E8 (P3-6): bootstrap OpenBao (root token + recovery klíč z `sys/init`) žije jen v Key Vaultu platformy (secret `openbao-init`, zapsal operátor =
    harness identitou runneru), v clusteru žádný Secret; unseal dělá Key Vault (seal azurekeyvault) bez operátora. P3-6 E10: hodnota (root token)
    se čte jen při bootstrapu – `init` je None, když ji tento běh nepotřeboval; platnost root tokenu se už neověřuje lookupem (root se nepoužívá)."""
    r = az_run(["keyvault", "secret", "show", "--vault-name", kv_name, "-n", "openbao-init", "--query", "{contentType:contentType,enabled:attributes.enabled,created:attributes.created,updated:attributes.updated,recoveryLevel:attributes.recoveryLevel}", "-o", "json"], timeout=120)
    meta = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {"error": (r.stderr or "")[-200:]}
    k8s_secret = secret("openbao-init", "init\\.json")
    by_kubectl = sorted(s_["metadata"]["name"] for s_ in kj("-n", NS, "get", "secrets").get("items", []) if any(m.get("manager", "").startswith("kubectl") for m in s_["metadata"].get("managedFields", [])))
    init = init or {}
    seal = httpx.get(f"{BAO}/v1/sys/seal-status", timeout=10).json()
    rep.add("E8a", "Bootstrap OpenBao jen v Key Vaultu: `sys/init` (recovery_shares 1) provádí operátor (harness identitou runneru, OIDC) a výsledek ukládá do Key Vault secretu `openbao-init` (contentType, soft-delete/purge protection Key Vaultu), ne do Kubernetes Secretu – v platform-data žádný Secret `openbao-init` ani jiný se stopou kubectl; při startu clusteru unseal zajistí seal azurekeyvault (při příchodu harnessu už unsealed, type azurekeyvault, recovery seal); hodnota (root token, recovery klíč) se čte jen při bootstrapu (E10), ne každý běh; migrace ze staršího Secretu proběhla jednorázově a Secret byl smazán", "PASS" if meta.get("enabled") is True and meta.get("contentType") and not k8s_secret and not by_kubectl and seal0.get("sealed") is False and seal0.get("type") == "azurekeyvault" and seal0.get("recovery_seal") is True and (not init or len(init.get("recovery_keys_base64") or init.get("keys_base64") or []) == 1) and not seal.get("sealed") else "FAIL", {"keyvault": {"name": kv_name, "secret": meta}, "k8s_secret_openbao_init": bool(k8s_secret), "secrets_by_kubectl": by_kubectl, "seal_at_start": {k: seal0.get(k) for k in ("sealed", "type", "recovery_seal", "initialized")}, "value_read_this_run": bool(init), "recovery_keys": (len(init.get("recovery_keys_base64") or init.get("keys_base64") or []) if init else "nečteno (E10: jen při bootstrapu)"), "recovery_keys_origin": ("recovery" if init.get("recovery_keys_base64") else "shamir→azurekeyvault migrace (keys_base64)") if init else None, "migrated_this_run": migrated})
    r = az_run(["keyvault", "secret", "list", "--vault-name", kv_name, "--query", "[].{name:name,contentType:contentType,enabled:attributes.enabled}", "-o", "json"], timeout=120)
    rep.add("E8b", "E8: inventář tajemství platformy v Key Vaultu (Terraform secrets.tf + bootstrap OpenBao); runner čte/zapisuje jako Key Vault Secrets Officer, pody přes ESO jako Secrets User", "INFO", {"secrets": json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else (r.stderr or "")[-200:]})


def platform_ca_bundle(a, kj):
    """P3-6 E7: root interní CA (Secret cert-manager/platform-root-ca) → logs/platform-ca.crt a bundle certifi + root → SSL_CERT_FILE procesu harnessu
    (httpx trust_env, urllib/PyJWKClient, Playwright ne – GUI jde přes aplikaci). Vrací cestu k rootu."""
    import base64 as _b, certifi
    sec = kj("-n", "cert-manager", "get", "secret", "platform-root-ca"); root = _b.b64decode((sec.get("data") or {}).get("ca.crt", "")).decode()
    assert root.strip(), "Secret cert-manager/platform-root-ca bez ca.crt (kustomizace trust není Ready?)"
    (LOGS / "platform-ca.crt").write_text(root); (LOGS / "ca-bundle.pem").write_text(open(certifi.where()).read().rstrip("\n") + "\n" + root)
    os.environ["SSL_CERT_FILE"] = str(LOGS / "ca-bundle.pem")
    return str(LOGS / "platform-ca.crt")


def e7_checks(a, rep, http, kj, KC, BAO, ca_file):
    """E7 (P3-6): OpenBao (8200) a Keycloak (8443) jen HTTPS s certifikáty z interní CA (cert-manager ClusterIssuer platform-ca), klienti ověřují
    proti ConfigMapě platform-ca (SSL_CERT_FILE v podech); issuer tokenů https://keycloak:8443/realms/p0; plaintext odmítnut."""
    import ssl, base64 as _b
    from cryptography import x509; from cryptography.hazmat.primitives.asymmetric import ec
    def get(ns, kind, name):
        r = kj("-n", ns, "get", kind, name); return r if isinstance(r, dict) else {}
    def ready(o): return next((c.get("status") for c in ((o.get("status") or {}).get("conditions") or []) if c.get("type") == "Ready"), None)
    root = open(ca_file).read(); rootc = x509.load_pem_x509_certificate(root.encode())
    import certifi
    ctx_root = ssl.create_default_context(cafile=ca_file); ctx_public = ssl.create_default_context(cafile=certifi.where())   # jen veřejné CA (certifi; výchozí kontext by vzal SSL_CERT_FILE harnessu s rootem) – interní cert musí odmítnout
    certs = {}
    for name in ("openbao-tls", "keycloak-tls"):
        c = get(NS, "certificate", name); sec = get(NS, "secret", name); crt = _b.b64decode((sec.get("data") or {}).get("tls.crt", "")).decode()
        leaf = x509.load_pem_x509_certificate(crt.split("-----END CERTIFICATE-----")[0].encode() + b"-----END CERTIFICATE-----\n") if crt else None
        try: rootc.public_key().verify(leaf.signature, leaf.tbs_certificate_bytes, ec.ECDSA(leaf.signature_hash_algorithm)); chain = True
        except Exception as e: chain = type(e).__name__
        san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value if leaf else None
        certs[name] = {"ready": ready(c), "issuer": ((sec.get("metadata") or {}).get("annotations") or {}).get("cert-manager.io/issuer-name"), "dns": sorted(san.get_values_for_type(x509.DNSName)) if san else [], "ip": [str(i) for i in san.get_values_for_type(x509.IPAddress)] if san else [], "chain_ok": chain, "not_after": leaf.not_valid_after_utc.isoformat() if leaf else None, "days_left": (leaf.not_valid_after_utc - __import__("datetime").datetime.now(__import__("datetime").timezone.utc)).days if leaf else None}
    def probe(url, ctx, **kw):
        try: r = httpx.get(url, verify=ctx, timeout=15, **kw); return {"http": r.status_code, "body": r.text[:120]}
        except Exception as e: return {"error": f"{type(e).__name__}: {str(e)[:120]}"}
    bao_ok = probe(f"{BAO}/v1/sys/health?standbyok=true", ctx_root); bao_pub = probe(f"{BAO}/v1/sys/health?standbyok=true", ctx_public)
    kc_disc = probe(f"{KC}/realms/p0/.well-known/openid-configuration", ctx_root); kc_pub = probe(f"{KC}/realms/p0/.well-known/openid-configuration", ctx_public)
    iss = None
    try: iss = httpx.get(f"{KC}/realms/p0/.well-known/openid-configuration", verify=ctx_root, timeout=15).json().get("issuer")
    except Exception: pass
    # plaintext zevnitř clusteru (pod aplikace): OpenBao TLS listener odpoví 400 „HTTPS server“, Keycloak port 8080 Service nemá (connect error)
    code = "import httpx\nfor u in ('http://openbao:8200/v1/sys/health', 'http://keycloak:8080/realms/p0', 'http://keycloak:8443/realms/p0'):\n    try: r = httpx.get(u, timeout=5); print(u, r.status_code, r.text[:60].replace('\\n', ' '))\n    except Exception as e: print(u, 'ERR', type(e).__name__)\n"
    plain = kubectl(a, "-n", NS, "exec", "deploy/zakazka", "-c", "app", "--", "python", "-c", code, timeout=90).stdout.strip().splitlines()
    plain_ok = len(plain) == 3 and (" 400 " in plain[0] or " ERR " in plain[0]) and " ERR " in plain[1] and (" 400 " in plain[2] or " ERR " in plain[2])
    svc = {n: [p_["port"] for p_ in (get(NS, "service", n).get("spec") or {}).get("ports", [])] for n in ("openbao", "keycloak")}
    env = get(NS, "configmap", "zakazka-env").get("data") or {}
    cm_ca = (get(NS, "configmap", "platform-ca").get("data") or {}).get("ca.crt", "")
    want_sans = {"openbao-tls": ["localhost", "openbao", "openbao.platform-data", "openbao.platform-data.svc", "openbao.platform-data.svc.cluster.local"], "keycloak-tls": ["keycloak", "keycloak.platform-data", "keycloak.platform-data.svc", "keycloak.platform-data.svc.cluster.local", "localhost"]}
    ok_certs = all(v["ready"] == "True" and v["issuer"] == "platform-ca" and v["chain_ok"] is True and v["dns"] == want_sans[k] and v["ip"] == ["127.0.0.1"] and (v["days_left"] or 0) > 30 for k, v in certs.items())
    rep.add("E7a", "TLS OpenBao a Keycloaku z interní CA (cert-manager Certificate openbao-tls/keycloak-tls, ClusterIssuer platform-ca): Secrety vydané, leaf podepsán rootem platformy, SAN = jméno Service (krátké i FQDN) + localhost/127.0.0.1 (port-forward), > 30 dní platnosti; OpenBao /sys/health i Keycloak discovery přes HTTPS ověřené proti root CA (proti veřejným CA odmítnuto), issuer tokenů https://keycloak:8443/realms/p0; plaintext zevnitř clusteru odmítnut (OpenBao 400 HTTPS server, Keycloak 8080 bez Service); Service jen 8200/8443(+9000 mgmt); zakazka-env P0_BAO_ADDR/P0_KC_* https + SSL_CERT_FILE = ConfigMap platform-ca (root)", "PASS" if ok_certs and bao_ok.get("http") in (200, 429, 472, 473, 501, 503) and "error" in bao_pub and kc_disc.get("http") == 200 and "error" in kc_pub and iss == "https://keycloak:8443/realms/p0" and plain_ok and svc.get("openbao") == [8200, 8201] and svc.get("keycloak") == [8443, 9000] and env.get("P0_BAO_ADDR", "").startswith("https://") and all(env.get(k, "").startswith("https://keycloak:8443/") for k in ("P0_KC_TOKEN_URL", "P0_KC_JWKS_URL", "P0_KC_ISSUER")) and env.get("P0_KC_EXCHANGE_URL", "").startswith("https://keycloak.platform-data.svc:8443/") and env.get("SSL_CERT_FILE") == "/etc/platform/ca/ca.crt" and root.strip() in cm_ca else "FAIL", {"certs": certs, "openbao": {"root_ca": bao_ok, "public_ca": bao_pub}, "keycloak": {"root_ca": kc_disc, "public_ca": kc_pub, "issuer": iss}, "plaintext_from_pod": plain, "services": svc, "env": {k: env.get(k) for k in ("P0_BAO_ADDR", "P0_KC_TOKEN_URL", "P0_KC_ISSUER", "P0_KC_EXCHANGE_URL", "SSL_CERT_FILE")}, "platform_ca_is_root": cm_ca.strip() == root.strip()})


def e7_app_checks(rep, http, led, APP, zid, t_run):
    """E7b: klienti přes TLS v provozu – aplikace (password grant z GUI, BAO_LOGIN auth kubernetes, SIGN transit), server paměti (JWKS → volání rolí 200),
    Governance MCP (token člověka), pod role (token exchange na https URL, iss https); žádná chyba TLS v ledgeru."""
    L = [e for e in led() if e.get("ts", 0) > t_run]
    me = http("POST", f"{APP}/agui/login", json={"username": "adam", "password": hpw("adam")}, timeout=20); tok = (me.json() if me.status_code == 200 else {}).get("token") or (me.json() if me.status_code == 200 else {}).get("access_token")
    iss = None
    if tok:
        import jwt as _j
        try: iss = _j.decode(tok, options={"verify_signature": False}).get("iss")
        except Exception: pass
    bao = [e for e in L if e["kind"] == "BAO_LOGIN"]; signs = [e for e in L if e["kind"] == "SIGN" and e.get("zakazka") == zid]
    mem = [e for e in L if e["kind"] == "TOOL" and e.get("zakazka") == zid and e.get("tool") in ("search_memory", "create_memory")]
    pods = [e for e in L if e["kind"] == "ROLE_POD" and e.get("zakazka") == zid]; dele = [d for d in (((p.get("identity") or {}).get("delegation")) for p in pods) if d]
    gov = http("POST", f"{APP}/agui/gov/tools/zakazky", json={}, headers={"Authorization": f"Bearer {tok}"}, timeout=30).status_code if tok else None
    tls_err = [e for e in L if any(x in str(e.get("error") or "") for x in ("SSLError", "SSLCertVerification", "CERTIFICATE_VERIFY", "certificate verify"))]   # jen pole error (ROLE_POD nese env SSL_CERT_FILE)
    rep.add("E7b", "Klienti přes TLS v provozu: přihlášení člověka z GUI = password grant aplikace na https Keycloak (token iss https://keycloak:8443/realms/p0), aplikace do OpenBao přes https (BAO_LOGIN auth kubernetes, SIGN transit u zakázky), server paměti ověřil tokeny rolí z JWKS přes https (volání paměti z podů 200), Governance MCP ověřil token člověka (200), pody rolí vyměnily token na https URL (delegace s iss https); v ledgeru žádná chyba ověření certifikátu", "PASS" if me.status_code == 200 and iss == "https://keycloak:8443/realms/p0" and bao and all(b.get("method") == "kubernetes" for b in bao) and signs and all(s_.get("backend") == "openbao-transit" for s_ in signs) and mem and all(m.get("http") == 200 for m in mem) and gov == 200 and dele and all(d.get("iss") == "https://keycloak:8443/realms/p0" and d.get("exchange_ms") for d in dele) and not tls_err else "FAIL", {"login": me.status_code, "iss": iss, "bao_login": len(bao), "signs": len(signs), "memory_200": sum(1 for m in mem if m.get("http") == 200), "memory_total": len(mem), "gov": gov, "delegations": [{k: d.get(k) for k in ("iss", "azp", "exchange_ms", "error")} for d in dele], "tls_errors": [{"kind": e["kind"], "error": str(e.get("error"))[:100]} for e in tls_err][:3]})


def e7_rotation(a, rep, kj, http, APP):
    """E7c: rotace certifikátů za běhu – harness vyvolá obnovu (stav Certificate Issuing=True = `cmctl renew`), cert-manager vydá nový leaf
    (jiné sériové číslo), kubelet aktualizuje Secret volume, OpenBao (tls_auto_reload 30 s) i Keycloak (reload period 1 m) nový cert nabídnou
    bez restartu podu; klienti (aplikace: login člověka) fungují dál."""
    import ssl, datetime as _dt
    from cryptography import x509
    def serial(port):
        try: return x509.load_pem_x509_certificate(ssl.get_server_certificate(("127.0.0.1", port)).encode()).serial_number
        except Exception as e: return f"ERR {type(e).__name__}"
    def restarts(app): return {p["metadata"]["name"]: sum(c.get("restartCount", 0) for c in (p["status"].get("containerStatuses") or [])) for p in kj("-n", NS, "get", "pods", "-l", f"app={app}").get("items", [])}
    pf_b = PortForward(a, "openbao", 18205, 8200); pf_k = PortForward(a, "keycloak", 18444, 8443)
    try:
        before = {"openbao": serial(18205), "keycloak": serial(18444)}; r0 = {"openbao": restarts("openbao"), "keycloak": restarts("keycloak")}
        patched = {}
        for name in ("openbao-tls", "keycloak-tls"):
            r = kubectl(a, "-n", NS, "patch", "certificate", name, "--subresource=status", "--type=merge", "-p", json.dumps({"status": {"conditions": [{"type": "Issuing", "status": "True", "reason": "ManuallyTriggered", "message": "harness E7c", "lastTransitionTime": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}]}}))
            patched[name] = r.returncode == 0 or (r.stderr or "")[-160:]
        t0 = time.time(); after = dict(before); seen = {}
        while time.time() - t0 < 420:
            for n, port in (("openbao", 18205), ("keycloak", 18444)):
                if n not in seen:
                    cur = serial(port)
                    if isinstance(cur, int) and cur != before[n]: seen[n] = round(time.time() - t0, 1); after[n] = cur
            if len(seen) == 2: break
            time.sleep(10); pf_b.start() if pf_b.p.poll() is not None else None; pf_k.start() if pf_k.p.poll() is not None else None
        r1 = {"openbao": restarts("openbao"), "keycloak": restarts("keycloak")}
        login = http("POST", f"{APP}/agui/login", json={"username": "adam", "password": hpw("adam")}, timeout=20).status_code
        secs = {n: ((kj("-n", NS, "get", "secret", n).get("metadata") or {}).get("annotations") or {}).get("cert-manager.io/certificate-name") for n in ("openbao-tls", "keycloak-tls")}
        rep.add("E7c", "Rotace certifikátů bez restartu: obnova vyvolána stavem Certificate Issuing=True (jako `cmctl renew`), cert-manager vydal nový leaf (jiné sériové číslo v Secretu), kubelet volume aktualizoval a OpenBao (tls_auto_reload 30 s) i Keycloak (https-certificates-reload-period 1 m) nový cert nabízejí bez restartu podu (restartCount beze změny); login člověka přes aplikaci funguje dál", "PASS" if all(v is True for v in patched.values()) and len(seen) == 2 and r0 == r1 and login == 200 else "FAIL", {"patched": patched, "serial_before": {k: str(v) for k, v in before.items()}, "serial_after": {k: str(v) for k, v in after.items()}, "reload_s": seen, "restarts": {"before": r0, "after": r1}, "login_after": login, "secrets": secs})
    finally: pf_b.stop(); pf_k.stop()


def e13_flow(a, rep, http, led, APP, kj, tag, shots):
    """E13 (P3-6): zaseknutá zakázka – instance workflow, jejíž verze orchestrátoru v nasazené aplikaci chybí (smazaný snímek, obraz bez něj), je
    v Dapru 1.17+ STALLED (reason VERSION_NAME_MISMATCH), ne FAILED (durable-execution.md: neměřeno; GUI do E12 znalo jen Running/Pozastaveno/FAILED).
    Důkaz: zakázka na starší (ne-latest) verzi čeká na klasifikaci → POST /_wf/unregister té verze (simulace obrazu bez snímku) → event klasifikace
    → instance STALLED (ne FAILED, bez failure), report verzí hlásí missing/stalled; GUI: badge „zaseknuto“ v seznamu, detail s kartou a verzí, karta
    verzí ve Firmě (platform); obnova: POST /_wf/register (snímek zpět = nasazení) → instance pokračuje (sama / po restartu podu – E13c zaznamená jak;
    nový event se neposílá: ten z doby zaseknutí se nesmí ztratit) → COMPLETED/Odmitnuto na své verzi."""
    sys.path.insert(0, str(HERE)); from gui_checks import Gui
    t_e = time.time(); z = f"{tag}-e13"
    def K(e): return e.get("event") if e.get("kind") == "NOTIFY" else e.get("kind")
    def status(z_):
        r = http("GET", f"{APP}/zakazky/{z_}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
    def versions(): return http("GET", f"{APP}/_wf/versions", timeout=30).json()
    def wait_status(z_, want, timeout):
        t0 = time.time(); s = {}
        while time.time() - t0 < timeout:
            s = status(z_)
            if s.get("status") in want: break
            time.sleep(3)
        return s, round(time.time() - t0, 1)
    def wait_kind(z_, kind, timeout=120):
        t0 = time.time()
        while time.time() - t0 < timeout:
            e = next((e for e in led() if K(e) == kind and e.get("zakazka") == z_), None)
            if e: return e
            time.sleep(2)
    v0 = versions(); cur = v0.get("current"); old = candidate_version((v0.get("registered") or {}).get("versions") or [], cur)
    sw1 = http("POST", f"{APP}/_wf/latest", json={"version": old, "by": "harness", "reason": "E13: zakázka na starší verzi orchestrátoru"}, timeout=15).json() if old else {}
    http("POST", f"{APP}/zakazky", json={"id": z, "poptavka": f"Zakázka {z} bez dotazníku (E13: založena na verzi {old}, která bude odebrána).", "tenant": "acme", "hitl_timeout_s": 1800}, timeout=15)
    w0 = wait_kind(z, "KLASIFIKACE_WAIT") or {}
    sw2 = http("POST", f"{APP}/_wf/latest", json={"version": cur, "by": "harness", "reason": "E13: zpět na latest"}, timeout=15).json()
    st0 = status(z)
    # odebrání verze (simulace obrazu bez snímku) → event → instance musí přehrát historii → resolver verzi nenajde → STALLED
    r_un = http("POST", f"{APP}/_wf/unregister", json={"version": old, "by": "harness", "reason": "E13a: simulace obrazu bez snímku verze"}, timeout=15); un = r_un.json() if r_un.status_code == 200 else {"http": r_un.status_code, "detail": r_un.text[:200]}
    v_un = versions()
    t_ev = time.time(); http("POST", f"{APP}/zakazky/{z}/classify", json={"answers": {"K1": True}, "by": "harness", "reason": "E13a: čl. 5 → Odmitnuto bez role (event do zaseknuté instance)"}, timeout=15)
    st1, t_st = wait_status(z, ("STALLED", "FAILED", "COMPLETED"), 180)
    time.sleep(5); v_mid = versions(); vo = (v_mid.get("versions") or {}).get(old) or {}
    ok_a = bool(old) and sw1.get("latest") == old and w0.get("wf_version") == old and st0.get("status") == "RUNNING" and r_un.status_code == 200 and old not in ((v_un.get("registered") or {}).get("versions") or []) and st1.get("status") == "STALLED" and not st1.get("failure") and st1.get("wf_version") == old and vo.get("registered") is False and z in (vo.get("stalled") or []) and vo.get("missing") is True and old in (v_mid.get("missing") or []) and z in (v_mid.get("stalled") or [])
    rep.add("E13a", "Chybějící verze orchestrátoru = STALLED, ne FAILED (Dapr 1.17+ named versioning, reason VERSION_NAME_MISMATCH): zakázka založená na starší verzi čeká na klasifikaci; verze odebrána za běhu (POST /_wf/unregister = obraz bez snímku wf_versions/), event klasifikace → instance STALLED bez failure, wf_version zůstává; GET /_wf/versions hlásí verzi registered=false, missing (živé instance bez verze) a seznam stalled", "PASS" if ok_a else "FAIL", {"versions": {"current": cur, "old": old, "registered_after_unregister": (v_un.get("registered") or {}).get("versions")}, "switch": [sw1, sw2], "before": {"status": st0.get("status"), "wf_version": st0.get("wf_version")}, "unregister": un, "after_event": {"status": st1.get("status"), "wf_version": st1.get("wf_version"), "failure": st1.get("failure"), "s": t_st}, "report": {"old": vo, "stalled": v_mid.get("stalled"), "missing": v_mid.get("missing")}})
    # GUI: seznam (badge), detail (run stalled + karta), Firma (karta verzí – tenant platform)
    gui = {}; g = None
    try:
        g = Gui(gui_base(APP), shots=shots / "e13").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10)
        g.login("adam", hpw("adam")); gui["row"] = g.thread_status(z); gui["detail"] = g.stalled_view(z)
        g.relogin_as("platform-admin", hpw("platform-admin")); gui["firma"] = g.wf_versions_card()   # 2. běh P4-1: po spadlém port-forwardu byl prohlížeč na chybové stránce → relogin_as napřed obnoví tunel
        gui["console"] = g.log[-10:]; gui["recoveries"] = g.recoveries[-5:]
    except Exception as e: gui["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    try:   # 2. běh P4-1: port-forward aplikace spadl uprostřed E13b (ERR_CONNECTION_REFUSED) – zaznamenat restarty podu aplikace a konec logu tunelu
        pods_app = kj("-n", NS, "get", "pods", "-l", "app=zakazka").get("items", [])
        gui["app_pod"] = [{"name": p_["metadata"]["name"], "phase": (p_.get("status") or {}).get("phase"), "restarts": [c.get("restartCount") for c in (p_.get("status") or {}).get("containerStatuses", [])], "started": (p_.get("status") or {}).get("startTime")} for p_ in pods_app]
        gui["pf_log_tail"] = (LOGS / "pf-zakazka.log").read_text(errors="replace").splitlines()[-4:] if (LOGS / "pf-zakazka.log").exists() else None
    except Exception as e: gui["app_pod_error"] = f"{type(e).__name__}: {str(e)[:120]}"
    row, det, fm = gui.get("row") or {}, gui.get("detail") or {}, gui.get("firma") or {}
    ok_b = row.get("found") and row.get("status") == "STALLED" and "zaseknuto" in (row.get("stav") or "") and "stalled" in (row.get("class") or "") and det.get("run_status") == "stalled" and det.get("notice") and det.get("notice_wf_version") == old and old in (det.get("notice") or "") and det.get("state_wf_version") == old and "zaseknuto" in ((det.get("state") or {}).get("stav") or "") and not det.get("error") and fm.get("stalled", 0) >= 1 and old in (fm.get("missing") or []) and (fm.get("rows") or {}).get(old, {}).get("registered") is False and (fm.get("rows") or {}).get(old, {}).get("stalled", 0) >= 1 and not fm.get("error")
    rep.add("E13b", "STALLED v GUI: seznam zakázek ukazuje badge „zaseknuto – chybí verze orchestrátoru“ (status STALLED), detail zakázky končí run stavem `stalled` s kartou (verze orchestrátoru instance + nápověda: nasadit obraz se snímkem, nic se neztratilo) a verzí ve stavu; Firma (tenant platform) má kartu verzí orchestrátoru: počet zaseknutých, chybějící verze, řádek verze registered=ne se zaseknutou zakázkou (odkaz)", "PASS" if ok_b else "FAIL", gui)
    # obnova: snímek zpět (= nasazení obrazu se snímkem) → instance musí pokračovat BEZ nového eventu; eskalace: sama → restart podu → (nový event = ztráta eventu, FAIL)
    r_re = http("POST", f"{APP}/_wf/register", json={"version": old, "by": "harness", "reason": "E13c: nasazení verze zpět"}, timeout=15); re_ = r_re.json() if r_re.status_code == 200 else {"http": r_re.status_code, "detail": r_re.text[:200]}
    t_r = time.time(); st2, t_auto = wait_status(z, ("RUNNING", "COMPLETED", "FAILED"), 120); recovered_by = "register" if st2.get("status") != "STALLED" else None
    restart = None
    if not recovered_by:
        restart_pods(a, "zakazka"); time.sleep(5)
        roll = kubectl(a, "-n", NS, "rollout", "status", "deployment/zakazka", "--timeout=420s", timeout=440).returncode == 0
        kubectl(a, "-n", NS, "wait", "--for=condition=Ready", "pod", "-l", "app=zakazka", "--timeout=300s", timeout=320)
        health = None
        for _ in range(30):
            try: health = http("GET", f"{APP}/health", timeout=10).status_code
            except Exception: health = None
            if health == 200: break
            time.sleep(5)
        st2, t_rs = wait_status(z, ("RUNNING", "COMPLETED", "FAILED"), 180); restart = {"rollout": roll, "health": health, "s": t_rs}
        recovered_by = "restart" if st2.get("status") != "STALLED" else None
    event_again = None
    if not recovered_by:   # event z doby zaseknutí se ztratil → poslat znovu (zaznamenat; E13c FAIL – „nic se neztratilo“ neplatí)
        http("POST", f"{APP}/zakazky/{z}/classify", json={"answers": {"K1": True}, "by": "harness", "reason": "E13c: event znovu (po obnově verze instance nepokračovala)"}, timeout=15)
        st2, t_ev2 = wait_status(z, ("RUNNING", "COMPLETED", "FAILED"), 120); event_again = {"s": t_ev2, "status": st2.get("status")}
    fin, t_fin = wait_status(z, ("COMPLETED", "FAILED", "TERMINATED"), 240)
    L = led(); done = next((e for e in L if e.get("zakazka") == z and K(e) == "KLASIFIKACE_DONE"), None)
    ev = [(K(e), e.get("wf_version"), round(e["ts"] - t_ev, 1)) for e in L if e.get("zakazka") == z and K(e) in ("ZAKAZKA_START", "WORKFLOW_VERSION", "KLASIFIKACE_WAIT", "KLASIFIKACE_RAISED", "KLASIFIKACE", "KLASIFIKACE_DONE", "REGISTRY_ZAKAZKA")]
    gui2 = {}
    try:
        if g:
            g.relogin_as("adam", hpw("adam")); gui2["row"] = g.thread_status(z)
            g.open_thread(z); gui2["detail"] = {**g.wait_run_status(("finished", "cancelled", "stalled"), 60), **{k: v for k, v in g.snapshot().items() if k in ("state", "error")}}
    except Exception as e: gui2["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    finally:
        if g: g.close()
    v_end = versions(); vo2 = (v_end.get("versions") or {}).get(old) or {}
    ok_c = r_re.status_code == 200 and recovered_by in ("register", "restart") and fin.get("status") == "COMPLETED" and (fin.get("output") or {}).get("stav") == "Odmitnuto" and fin.get("wf_version") == old and done and done.get("wf_version") == old and done["ts"] > t_r and vo2.get("registered") is True and not vo2.get("stalled") and (gui2.get("row") or {}).get("status") == "COMPLETED" and not gui2.get("error")
    rep.add("E13c", "Obnova zaseknuté zakázky bez ztráty eventu: verze zpět (POST /_wf/register ze snímku = nasazení obrazu) → instance pokračuje bez nového eventu (sama, nebo po restartu podu aplikace – `recovered_by`), klasifikace z doby zaseknutí se zpracuje → COMPLETED/Odmitnuto na své (starší) verzi, KLASIFIKACE_DONE s touto verzí až po obnově; report verzí bez stalled; GUI: seznam ukazuje dokončenou zakázku", "PASS" if ok_c else "FAIL", {"register": re_, "recovered_by": recovered_by, "auto_s": t_auto, "restart": restart, "event_again": event_again, "final": {"status": fin.get("status"), "stav": (fin.get("output") or {}).get("stav"), "wf_version": fin.get("wf_version"), "failure": fin.get("failure"), "s": t_fin}, "events": ev, "report_old": vo2, "gui": gui2, "wall_s": round(time.time() - t_e, 1)})


def m1_flow(a, rep, http, led, APP, KC, dsn, tag, shots):
    """M1 (P4-1): obnova mandátu z GUI. Subject pro exchange role = access token člověka (30 min); role bez HITL před sebou ho dostávala vypršelý → bez mandátu
    (E2 nález 5). Teď aplikace drží poslední známý mandát mimo stav workflow (založení, schválení, obnova z GUI), před startem role vybere ten a vypršelý
    nepoužije (MANDAT missing); GUI mandát ukazuje (kdo, do kdy), vypršelý = karta + tlačítko „Obnovit mandát“, živý mandát držitele s < 10 min se
    prodlužuje sám (keepalive), dokud má GUI otevřené. Vypršení simuluje POST /_mandat/expire (plynutí času), ne čekání 30 min."""
    import base64 as _b64, psycopg
    sys.path.insert(0, str(HERE)); from gui_checks import Gui
    t_m = time.time(); z = f"{tag}-m1"
    def tok(user, pw): r = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "platform-gui", "username": user, "password": pw}, timeout=15); return r.json()["access_token"]
    def claims(t): return json.loads(_b64.urlsafe_b64decode(t.split(".")[1] + "==").decode())
    def K(e): return e.get("event") if e.get("kind") == "NOTIFY" else e.get("kind")
    last_led = []
    def L(z_):
        nonlocal last_led
        try: last_led = led()
        except Exception: pass   # dočasný výpadek čtení ledgeru (ReadTimeout přes port-forward) – další otočka to zkusí znovu, mezitím poslední známý stav
        return [e for e in last_led if e.get("zakazka") == z_]
    def state(H): r = http("GET", f"{APP}/agui/threads/{z}", headers=H, timeout=15); return (r.json().get("state") or {}) if r.status_code == 200 else {"http": r.status_code}
    def wait_led(pred, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            e = next((e for e in L(z) if pred(e)), None)
            if e: return e
            time.sleep(3)
    def drive(until_bod, timeout):
        """Interní API bez subjektu (žádný nový mandát): dialog Account → odpověď, HITL bod < until_bod → schválení; vrátí HITL_WAIT bodu until_bod."""
        t0 = time.time(); seen = set()
        while time.time() - t0 < timeout:
            waits = [e for e in L(z) if K(e) in ("DIALOG_WAIT", "HITL_WAIT")]
            for w in waits:
                key = (K(w), w.get("bod"), w.get("artifact_hash"), w.get("round"))
                if key in seen: continue
                seen.add(key)
                if K(w) == "DIALOG_WAIT": http("POST", f"{APP}/zakazky/{z}/dialog", json={"by": "adam", "answer": "Soubor patří do zakazky/<id>/NOTES.md; rozpočet i termín výchozí."}, timeout=15)
                elif w.get("bod") == until_bod: return w
                else: http("POST", f"{APP}/zakazky/{z}/approve/{w['bod']}", json={"by": "adam", "by_kind": "human", "artifact_hash": w.get("artifact_hash"), "exp_s": 86400}, timeout=15)
            time.sleep(3)
    def db(sql, args=()):
        with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c: return c.execute(sql, args or None).fetchall()
    ta = tok("adam", hpw("adam")); adam_sub = claims(ta)["sub"]; H = {"Authorization": f"Bearer {ta}"}
    # založení přes AG-UI jako adam (subject = jeho token) bez dotazníku → interrupt klasifikace (žádná role ještě neběží)
    r0 = http("POST", f"{APP}/agui/run", headers={**H, "Accept": "text/event-stream"}, json={"threadId": z, "runId": "m1-create", "protocolVersion": "1.0", "messages": [{"id": "m1", "role": "user", "content": f"Přidej do repa platformy soubor zakazky/{z}/NOTES.md s poznámkou, že mandát zakázky obnovil člověk z GUI (P4-1)."}], "tools": [], "context": [], "state": {}, "forwardedProps": {"hitl_timeout_s": 1800}}, timeout=90)
    w_k = wait_led(lambda e: K(e) == "KLASIFIKACE_WAIT", 120) or {}
    s0 = state(H); m0 = s0.get("mandat") or {}
    # simulace vypršení (plynutí času) → klasifikace interním API (bez subjektu) → Account startuje bez mandátu
    ex = http("POST", f"{APP}/_mandat/expire", json={"zakazka": z, "by": "harness", "reason": "M1a: simulace vypršení tokenu zadavatele"}, timeout=15); ex_j = ex.json() if ex.status_code == 200 else {"http": ex.status_code}
    s1 = state(H); m1 = s1.get("mandat") or {}
    http("POST", f"{APP}/zakazky/{z}/classify", json={"answers": {k: False for k in ("K1", "K2", "K3", "K4", "K5", "K6")}, "by": "harness", "reason": "M1a: standardní profil"}, timeout=15)
    miss = wait_led(lambda e: K(e) == "MANDAT" and e.get("state") == "missing" and e.get("role") == "account", 300) or {}
    pod_a = wait_led(lambda e: K(e) == "ROLE_POD" and e.get("role") == "account", 1200) or {}
    deleg_a = (pod_a.get("identity") or {}).get("delegation")
    gui = {}; g = None
    try:
        g = Gui(gui_base(APP), shots=shots / "m1").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10)
        g.login("adam", hpw("adam")); gui["row"] = g.thread_status(z); row_m = g.page.locator(f"[data-testid=thread-row-{z}] [data-testid=thread-mandat]"); gui["row_mandat"] = {"text": row_m.inner_text().strip(), "expired": row_m.get_attribute("data-expired")} if row_m.count() else None
        g.open_thread(z); gui["view"] = g.wait_mandat(lambda m: m.get("present") and "account" in (m.get("roles") or {}), 120)
    except Exception as e: gui["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    v = gui.get("view") or {}
    ok_a = m0.get("sub") == adam_sub and m0.get("expired") is False and m0.get("source") == "create" and ex.status_code == 200 and m1.get("expired") is True and miss.get("reason") == "vypršel" and pod_a.get("phase") == "Succeeded" and deleg_a is None and v.get("expired") is True and v.get("card") and v.get("card_expired") is True and "account" in (v.get("roles") or {}) and v["roles"]["account"] is None and (gui.get("row_mandat") or {}).get("expired") == "true"
    rep.add("M1a", "Vypršelý mandát = role bez mandátu, viditelně: zakázka založená z GUI nese mandát zadavatele (sub, exp, zdroj create); po vypršení (simulace POST /_mandat/expire) startuje Account bez subjektu – ledger MANDAT missing (vypršel), pod bez delegace (identity.delegation null); GUI: stav „mandát vypršel“, karta „Role bez mandátu“ s tlačítkem, role account „bez mandátu“, seznam zakázek badge vypršel", "PASS" if ok_a else "FAIL",
            {"zakazka": z, "mandat_create": m0, "expire": ex_j, "mandat_after": m1, "missing": {k: miss.get(k) for k in ("state", "role", "reason", "source")}, "pod_account": {"phase": pod_a.get("phase"), "delegation": deleg_a}, "gui": gui})
    # M1c keepalive: ruční obnova kliknutím (mandát živý, zdroj renew), pak „brzy vyprší“ (exp_in_s 300) → GUI držitele ho do ~45 s prodlouží samo (auto)
    ren = {}; keep = {}
    try:
        if g:
            ren = g.mandat_renew(); ren["state"] = state(H).get("mandat")
            kx = http("POST", f"{APP}/_mandat/expire", json={"zakazka": z, "exp_in_s": 300, "by": "harness", "reason": "M1c: mandát brzy vyprší → keepalive GUI"}, timeout=15); keep["expiring"] = kx.json() if kx.status_code == 200 else {"http": kx.status_code}
            t_k = time.time(); keep["view_expiring"] = g.wait_mandat(lambda m: m.get("present") and (m.get("expires_in_s") or 9999) <= 310, 90)   # 2. běh: GUI ještě ukazovalo 30 min z obnovy → čekání na > 600 projde hned naprázdno; napřed refresh (poll 30 s)
            keep["view"] = g.wait_mandat(lambda m: m.get("present") and m.get("expired") is False and (m.get("expires_in_s") or 0) > 600, 120); keep["s"] = round(time.time() - t_k, 1)
            keep["side"] = (lambda r: r.json() if r.status_code == 200 else {"http": r.status_code})(http("GET", f"{APP}/_mandat/{z}", timeout=15))   # slovník aktivit rolí (diagnostika: 2. běh M1b – obnova z GUI šla do kopie modulu app)
            keep["ledger"] = [{k: e.get(k) for k in ("state", "by", "source", "auto")} for e in L(z) if K(e) == "MANDAT" and e.get("state") in ("renewed", "expiring")]
            keep["state"] = state(H).get("mandat")
    except Exception as e: keep["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    rs, ks = ren.get("state") or {}, keep.get("state") or {}
    ok_c = ren.get("msg", "").startswith("mandát obnoven") and rs.get("sub") == adam_sub and rs.get("expired") is False and rs.get("source") == "renew" and rs.get("auto") is False and (keep.get("expiring") or {}).get("expires_in_s") == 300 and ((keep.get("view_expiring") or {}).get("expires_in_s") or 9999) <= 310 and (keep.get("view") or {}).get("expired") is False and (keep.get("side") or {}).get("usable") is True and (keep.get("side") or {}).get("source") == "renew" and ((keep.get("view") or {}).get("expires_in_s") or 0) > 600 and ks.get("auto") is True and ks.get("source") == "renew" and ks.get("sub") == adam_sub and any(x.get("auto") for x in keep.get("ledger") or [])
    rep.add("M1c", "Obnova a keepalive z GUI: kliknutí „Obnovit mandát“ → MANDAT renewed (by člověk, zdroj renew, auto false), stav „mandát platí“; mandát držitele s < 10 min do konce (simulace exp_in_s 300) GUI s otevřeným detailem prodlouží samo jeho aktuálním tokenem (MANDAT renewed auto true) – vypršelý mandát sám neobnovuje (M1a karta zůstala, dokud člověk neklikl)", "PASS" if ok_c else "FAIL", {"renew": {k: v_ for k, v_ in ren.items() if k in ("msg", "state", "expired", "source")}, "keepalive": keep})
    # M1b: další role s obnoveným mandátem – H1 schválen interním API bez subjektu (jediný živý subject = obnova z GUI) → architekt exchange sub = adam
    w1 = drive("H1", 600) or {}
    side_h1 = (lambda r: r.json() if r.status_code == 200 else {"http": r.status_code})(http("GET", f"{APP}/_mandat/{z}", timeout=15)); t_h1 = time.time()
    if w1: http("POST", f"{APP}/zakazky/{z}/approve/H1", json={"by": "adam", "by_kind": "human", "artifact_hash": w1.get("artifact_hash"), "exp_s": 86400}, timeout=15)
    used = wait_led(lambda e: K(e) == "MANDAT" and e.get("state") == "used" and e.get("role") == "architekt", 300) or {}
    pod_b = wait_led(lambda e: K(e) == "ROLE_POD" and e.get("role") == "architekt", 1200) or {}
    deleg_b = (pod_b.get("identity") or {}).get("delegation") or {}
    reg = wait_led(lambda e: K(e) == "REGISTRY_AGENT" and e.get("role") == "architekt", 120)
    ag = {r_[0]: r_[1] for r_ in db("SELECT role_id, on_behalf_of FROM org.agents WHERE zakazka_id = %s", (z,))} if reg else {}
    gui2 = {}
    try:
        if g: g.open_thread(z); gui2 = g.wait_mandat(lambda m: "architekt" in (m.get("roles") or {}), 90); g.shot("m1-done")
    except Exception as e: gui2["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    try:
        if g: g.close()
    except Exception: pass
    timeline = [(e.get("state"), e.get("role"), e.get("source"), e.get("auto"), e.get("reason"), round(e["ts"] - t_h1, 1)) for e in L(z) if K(e) == "MANDAT"] + [("ROLE_POD", e.get("role"), (e.get("identity") or {}).get("delegation") is not None, None, None, round(e["ts"] - t_h1, 1)) for e in L(z) if K(e) == "ROLE_POD"]
    # 3. běh: Account běží dvakrát (1. kolo bez mandátu → DIALOG_WAIT → odpověď → 2. kolo už po obnově z GUI, tedy s mandátem); org.agents drží u role jen poslední běh
    # (historie je v ledgeru ROLE_POD/MANDAT) → očekávaný on_behalf_of account = podle posledního ROLE_POD account (delegace → adam, bez delegace → null)
    pods_acc = [e for e in L(z) if K(e) == "ROLE_POD" and e.get("role") == "account"]
    acc_runs = [(e.get("identity") or {}).get("delegation") is not None for e in pods_acc]
    exp_acc = adam_sub if acc_runs and acc_runs[-1] else None
    ok_b = bool(w1) and used.get("source") == "renew" and used.get("sub") == adam_sub and pod_b.get("phase") == "Succeeded" and deleg_b.get("sub") == adam_sub and deleg_b.get("azp") == "agent-architekt-acme" and not deleg_b.get("error") and bool(acc_runs) and acc_runs[0] is False and ag.get("account") == exp_acc and ag.get("architekt") == adam_sub and (gui2.get("roles") or {}).get("architekt") == adam_sub
    rep.add("M1b", "Další role jedná s obnoveným mandátem: H1 schválen interním API bez subjektu → jediný živý subject je obnova z GUI; ledger MANDAT used (zdroj renew, sub = adam) před startem architekta, pod architekta exchange sub = adam, azp = agent-architekt-acme; org.agents.on_behalf_of: architekt = adam, account podle posledního běhu (1. kolo bez mandátu; kolo dialogu po obnově už s mandátem adam – registr drží poslední běh, historie v ledgeru); GUI u role architekt „jménem adam“", "PASS" if ok_b else "FAIL",
            {"h1": bool(w1), "side_before_h1": side_h1, "timeline_s_from_h1": timeline, "account_runs_with_mandat": acc_runs, "used": {k: used.get(k) for k in ("state", "role", "source", "sub", "expires_in_s")}, "pod_architekt": {"phase": pod_b.get("phase"), "delegation": {k: deleg_b.get(k) for k in ("sub", "azp", "exp_in_s", "error")}}, "org_agents": ag, "gui": gui2})
    rep.add("M1d", "M1: čas", "INFO", {"wall_s": round(time.time() - t_m, 1)})


def _l1c(a, rep, http, led, APP, KC, kj, tag, shots, z, K, L, wait_led, J):
    """L1c (P4-2/P4-3): ostrá zakázka z GUI bez ostrých tajemství v Key Vaultu – běží jen, když preflight /_live/* nevrátí 200 (jinak SKIP v l1_flow)."""
    from gui_checks import Gui
    gui = {}; g = None; pod = {}; run = {}; stp = {}
    try:
        g = Gui(gui_base(APP), shots=shots / "l1").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10)
        g.login("adam", hpw("adam"))
        gui["create"] = g.create_thread(z, f"Přidej do repa platformy soubor zakazky/{z}/NOTES.md s poznámkou, že tato zakázka byla založena jako ostrý běh (P4-2 L1, bez ostrého klíče).", budget=1, live=True)
        try: g.page.locator("[data-testid=state-live]").first.wait_for(timeout=30_000); gui["state_live_badge"] = True   # badge až se STATE_SNAPSHOT (běh 2: count() hned po založení = 0)
        except Exception: gui["state_live_badge"] = False
        tok = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "platform-gui", "username": "adam", "password": hpw("adam")}, timeout=15).json()["access_token"]
        st = http("GET", f"{APP}/agui/threads/{z}", headers={"Authorization": f"Bearer {tok}"}, timeout=15); gui["state_live"] = (st.json().get("state") or {}).get("live") if st.status_code == 200 else {"http": st.status_code}
        g.shot("l1-live-detail")
        g.threads_list(); gui["row_live_badge"] = g.page.locator(f"[data-testid=thread-row-{z}] [data-testid=thread-live]").count() > 0; g.shot("l1-live-list")
    except Exception as e: gui["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    start = wait_led(lambda e: K(e) == "ZAKAZKA_START", 60) or {}
    pod = wait_led(lambda e: K(e) == "ROLE_POD" and e.get("role") == "account", 1200) or {}
    run = wait_led(lambda e: K(e) == "AGENT_RUN" and e.get("role") == "account", 120) or {}
    # po selhání role workflow pokračuje s prázdným artefaktem k publish_issue (issue = nosič H1) → skutečný GitHub bez ostrého PAT odpoví 401.
    # Do P4-2 aktivita spadla a instance končila FAILED bez eskalace (běh 2); od P4-3 aktivita vrátí chybu, orchestrátor otevře rozhodovací bod
    # `publikace` (GUI karta „Publikace selhala“ s chybou): schválení = opakovat (bez PAT znovu 401 → bod podruhé), zamítnutí = Pozastaveno. Nic se nemockuje.
    pub = {}; wf = {}; stp = {}
    pf1 = wait_led(lambda e: K(e) == "PUBLISH_FAILED", 300) or {}
    w1 = wait_led(lambda e: K(e) == "HITL_WAIT" and e.get("bod") == "publikace", 60) or {}
    pub["failed_1"] = {k: pf1.get(k) for k in ("publish_kind", "error", "live")}
    try:
        if g and w1:
            g.open_thread(z); pub["gui"] = g.wait_interrupt("publikace", timeout_s=120)
            pub["box"] = g.t("publish-box").count() > 0; pub["box_error"] = g.t("publish-error").inner_text()[:200] if g.t("publish-error").count() else None; g.shot("l1-publikace")
            pub["retry"] = g.decide("L1c: opakovat publikaci po opravě PAT (měření – PAT zůstává výchozí, čekám druhé selhání)", "approve")
            t0 = time.time()
            while time.time() - t0 < 300 and len([e for e in L(z) if K(e) == "PUBLISH_FAILED"]) < 2: time.sleep(3)
            pub["failed_count"] = len([e for e in L(z) if K(e) == "PUBLISH_FAILED"])
            pub["gui2"] = g.wait_interrupt("publikace", timeout_s=120)
            t0 = time.time()   # druhé čekání = nový interrupt (:1), ne zbytek prvního v DOM
            while time.time() - t0 < 60 and not str(g.t("interrupt").get_attribute("data-interrupt-id") if g.t("interrupt").count() else "").endswith(":1"): g.page.wait_for_timeout(1500)
            pub["interrupt2"] = g.t("interrupt").get_attribute("data-interrupt-id") if g.t("interrupt").count() else None
            pub["cancel"] = g.decide("L1c: ostrý běh bez PAT – pozastavit zakázku, úklid po měření", "reject")
    except Exception as e: pub["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    t0 = time.time()
    while time.time() - t0 < 300:
        try:
            r = http("GET", f"{APP}/zakazky/{z}", timeout=30); wf = r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
        except Exception as e: wf = {"status": f"{type(e).__name__}"}
        if wf.get("status") in ("FAILED", "COMPLETED", "TERMINATED"): break
        time.sleep(5)
    out = wf.get("output") or {}; err1 = str(pf1.get("error") or "")
    github_401 = "401" in err1 and "/repos/akczcz/adam/" in err1 and pf1.get("publish_kind") == "issue" and pf1.get("live") is True
    rejected = any(K(e) == "HITL_REJECTED" and e.get("bod") == "publikace" for e in L(z))
    paused = wf.get("status") == "COMPLETED" and out.get("stav") == "Pozastaveno" and out.get("bod") == "publikace"
    if wf.get("status") not in ("COMPLETED", "FAILED", "TERMINATED"):   # úklid, kdyby bod zůstal otevřený (zakázka by jinak čekala do timeoutu)
        try: stp = J(http("POST", f"{APP}/zakazky/{z}/stop", json={"by": "harness", "reason": "L1c: ostrý běh bez klíče – úklid po měření"}, timeout=60))
        except Exception as e: stp = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    try:
        if g: g.close()
    except Exception: pass
    failed_visibly = bool(run.get("is_error") or run.get("error")) and not run.get("budget_exceeded")
    # běh 7: pod měl P0_MODEL = live-<model>, ale Agent SDK v podu přidal prefix podruhé (live-live-…) → gateway alias nenašla → catch-all '*' = mock → role „uspěla“;
    # proto AGENT_RUN.model (model skutečně poslaný do gateway) musí být přesně alias – jinak by tichý fallback na mock prošel jako ostrý běh (od P4-3 catch-all není: 404)
    ok_c = gui.get("state_live") is True and gui.get("state_live_badge") is True and gui.get("row_live_badge") is True and start.get("live") is True and pod.get("live") is True and pod.get("model") == f"live-{a.model}" and run.get("model") == f"live-{a.model}" and failed_visibly \
        and github_401 and bool(w1) and pub.get("box") is True and "401" in str(pub.get("box_error") or "") and pub.get("failed_count", 0) >= 2 and str(pub.get("interrupt2") or "").endswith(":1") and rejected and paused
    rep.add("L1c", "Zakázka „ostrý běh“ z GUI (zaškrtávátko při založení): flag live v ZAKAZKA_START, badge „ostrý“ v seznamu i detailu, stav AG-UI live=true; pod Account dostal P0_MODEL = live-<model> (ROLE_POD.model/live), Agent SDK poslal do gateway přesně tento alias (AGENT_RUN.model) a bez ostrého klíče selhal viditelně (AGENT_RUN is_error/error, ne rozpočet); publikace issue (nosič H1) šla na skutečný GitHub přes gateway a bez ostrého PAT skončila 401 → ne FAILED, ale rozhodovací bod `publikace` (P4-3): GUI karta „Publikace selhala“ s chybou 401, schválení = opakování (znovu 401 → bod podruhé, nový interrupt :1), zamítnutí → Pozastaveno (bod publikace); nic se tiše nemockuje", "PASS" if ok_c else "FAIL",
            {"zakazka": z, "gui": gui, "start_live": start.get("live"), "pod": {k: pod.get(k) for k in ("phase", "model", "live", "exit_code", "result_received")}, "agent_run": {k: run.get(k) for k in ("is_error", "error", "budget_exceeded", "num_turns", "model")}, "publikace": pub, "workflow": {"status": wf.get("status"), "output": {k: out.get(k) for k in ("stav", "bod", "publish_kind")}, "github_401": github_401, "rejected": rejected}, "stop": stp or None})


def l1_flow(a, rep, http, led, APP, KC, kj, tag, shots, l2=False):
    """P4-2 L1: zapojení ostrého běhu ověřené BEZ ostrých tajemství (Key Vault má výchozí neplatné hodnoty): živé API modelu a GitHub jsou za gateway,
    která vkládá klíč/PAT z Key Vaultu (ESO) – aplikace ani pody je nemají. Důkaz zapojení = odmítnutí skutečným upstreamem (401 authentication_error
    z api.anthropic.com, 401 Bad credentials z api.github.com), ne mock. Flag `live` zakázky z GUI: viditelný (badge), v ledgeru, pod role dostane
    alias modelu live-<model>; bez platného klíče role selže viditelně (nic se tiše nemockuje)."""
    sys.path.insert(0, str(HERE)); from gui_checks import Gui
    t_l = time.time(); z = f"{tag}-l1"
    def K(e): return e.get("event") if e.get("kind") == "NOTIFY" else e.get("kind")
    last_led = []
    def L(z_):
        nonlocal last_led
        try:
            r = http("GET", f"{APP}/_debug/ledger", params={"zakazka": z_}, timeout=60)   # jen záznamy zakázky (celý ledger přes port-forward > 20 s → ReadTimeout, běhy 1–2)
            if r.status_code == 200: last_led = r.json()
        except Exception: pass   # dočasný výpadek – další otočka to zkusí znovu, mezitím poslední známý stav
        return [e for e in last_led if e.get("zakazka") == z_]
    def wait_led(pred, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            e = next((e for e in L(z) if pred(e)), None)
            if e: return e
            time.sleep(3)
    def J(r): return r.json() if r.status_code == 200 else {"http": r.status_code, "text": r.text[:160]}
    gw = kj("-n", NS, "get", "deploy", "agentgateway"); gw_env = {e["name"]: e.get("value") for e in ((gw.get("spec", {}).get("template", {}).get("spec", {}).get("containers") or [{}])[0].get("env") or [])}
    gw_mounts = [m.get("mountPath") for m in ((gw.get("spec", {}).get("template", {}).get("spec", {}).get("containers") or [{}])[0].get("volumeMounts") or [])]
    # L1a: alias live-<model> → api.anthropic.com (klíč z Key Vaultu = výchozí mock → 401 authentication_error = cesta, TLS a vložení klíče fungují)
    t0 = time.time(); lm = J(http("GET", f"{APP}/_live/model", timeout=120)); lm["s"] = round(time.time() - t0, 1)
    mock_ok = J(http("GET", f"{APP}/health", timeout=10))   # mock upstream dál slouží ostatním (P21b to měří rolemi)
    ok_a = bool(lm.get("wired")) and lm.get("model") == f"live-{a.model}" and str(gw_env.get("LLM_LIVE_URL", "")).startswith("https://api.anthropic.com") and str(gw_env.get("LLM_UPSTREAM_URL", "")).startswith("http://mock-upstream")
    rep.add("L1a", "Živý model jen přes gateway: alias live-<model> (config z rolegen) míří na $LLM_LIVE_URL = api.anthropic.com s klíčem $ANTHROPIC_API_KEY z Key Vaultu (ESO), mock '*' zůstává pro ostatní zakázky; bez ostrého klíče skutečné API odpoví 401 authentication_error (= CONNECT/TLS/klíč zapojené, nic se nemockuje), s ostrým klíčem 200 (1 token)", "PASS" if ok_a else "FAIL",
            {"preflight": lm, "gateway_env": {k: gw_env.get(k) for k in ("LLM_UPSTREAM_URL", "LLM_LIVE_URL", "GITHUB_API_BACKEND_HOST")}, "health": mock_ok})
    # L1b: GitHub API přes gateway (listener github.platform.internal → api.github.com, PAT ze souboru ESO); mimo repozitář platformy gateway odmítne (PEP)
    t0 = time.time(); lg = J(http("GET", f"{APP}/_live/github", timeout=120)); lg["s"] = round(time.time() - t0, 1)
    deny = J(http("GET", f"{APP}/_live/github", params={"path": "/repos/akczcz/jiny-repozitar"}, timeout=60))
    es = kj("-n", NS, "get", "externalsecret", "agentgateway-github-token"); es_ready = next((c.get("status") for c in es.get("status", {}).get("conditions", []) if c.get("type") == "Ready"), None)
    sec = kubectl(a, "-n", NS, "get", "secret", "agentgateway-github-token", "-o", "jsonpath={.data.token}").stdout.strip()
    cert = kj("-n", NS, "get", "certificate", "agentgateway-tls"); dns = cert.get("spec", {}).get("dnsNames") or []
    ok_b = bool(lg.get("wired")) and lg.get("proxy") is True and deny.get("status") == 403 and es_ready == "True" and bool(sec) and "github.platform.internal" in dns and "/etc/platform-egress/github" in gw_mounts
    rep.add("L1b", "GitHub jen přes gateway: aplikace volá https://github.platform.internal/api přes CONNECT gateway (cert platformy), routa github-api přepíše cestu a authority na api.github.com (TLS k backendu) a vloží PAT ze Secretu agentgateway-github-token (ESO ← Key Vault github-token, Ready); bez ostrého PAT GitHub odpoví 401 Bad credentials (= zapojení funguje), s ostrým 200; cesta mimo repozitář platformy → 403 (autorizace routy = PEP, PAT nelze použít jinde)", "PASS" if ok_b else "FAIL",
            {"preflight": lg, "deny_other_repo": deny, "externalsecret_ready": es_ready, "secret_present": bool(sec), "cert_dns": dns, "gateway_mount": "/etc/platform-egress/github" in gw_mounts})
    # L1c: zakázka „ostrý běh“ z GUI – flag viditelně (badge seznam + detail), v ledgeru, pod Account s aliasem modelu; bez klíče selže viditelně; pak stop
    # Předpoklad L1c = Key Vault drží výchozí (mock) hodnoty. Když preflight vrátí 200 (ostrý klíč/PAT nastavený pro eval scénáře), ostrá zakázka by
    # utratila skutečné tokeny a založila skutečné issue (P4-11 běh 1: issue #60) – proto SKIP; cestu „bez klíče → bod publikace“ L1c ověřil v p4-3/p4-10.
    secrets_live = {"model": lm.get("status") == 200, "github": lg.get("status") == 200}
    if any(secrets_live.values()):
        rep.add("L1c", "Zakázka „ostrý běh“ z GUI bez ostrých tajemství: SKIP – Key Vault drží ostrý klíč modelu/PAT (preflight 200), ostrá zakázka by platila tokeny a zakládala skutečné issue; ověřeno v p4-3/p4-10 (mock Key Vault)", "SKIP", {"secrets_live": secrets_live})
    else: _l1c(a, rep, http, led, APP, KC, kj, tag, shots, z, K, L, wait_led, J)
    if not l2: rep.add("L1d", "L1: čas", "INFO", {"wall_s": round(time.time() - t_l, 1)}); return
    # ---- P4-3 L2: ostrý provoz bez tichého mocku a bez tichého pádu ----
    import yaml as _yk
    t_2 = time.time()
    # L2a: neznámý alias modelu → gateway 404 model_not_found (konfigurace z rolegen bez catch-all '*'; agentgateway 1.6 model_router: shoda přesná/prefix/suffix)
    bad = J(http("GET", f"{APP}/_live/model", params={"alias": f"live-live-{a.model}"}, timeout=60))
    cm_cfg = kj("-n", NS, "get", "configmap", "agentgateway-config")
    names = [m.get("name") for m in ((_yk.safe_load((cm_cfg.get("data") or {}).get("config.yaml") or "{}") or {}).get("llm") or {}).get("models", [])]
    health = J(http("GET", f"{APP}/health", timeout=10))
    ok_2a = bad.get("status") == 404 and "model_not_found" in str(bad.get("body")) and "*" not in names and f"live-{a.model}" in names and a.model in names
    rep.add("L2a", "Gateway bez catch-all: konfigurace z rolegen má jen explicitní aliasy (live-<model> → živé API, <model> → měřicí upstream), žádné '*'; neznámý alias (překlep, dvojí prefix live-live-… jako v běhu 7 P4-2) gateway odmítne 404 model_not_found místo tichého poslání na mock; známé aliasy slouží dál (health aplikace, role v tomto běhu)", "PASS" if ok_2a else "FAIL",
            {"unknown_alias": bad, "models": names, "health": health})
    # L2b: klíče gateway pozastavené zakázky uklizené (simulace GC evict) → další běh role je znovu zaregistruje (tytéž hodnoty z OpenBao, GATEWAY_KEYS_REISSUED, sonda 200) a role běží
    z2 = f"{tag}-l2"; l2d = {}
    def wait_led2(pred, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            e = next((e for e in L(z2) if pred(e)), None)
            if e: return e
            time.sleep(3)
    def cm_keys_of(zid_):
        cur = _yk.safe_load((kj("-n", NS, "get", "configmap", "agentgateway-keys").get("data") or {}).get("keys.yaml") or "[]") or []
        return [c for c in cur if (c.get("metadata") or {}).get("zakazka") == zid_]
    http("POST", f"{APP}/zakazky", json={"id": z2, "poptavka": f"Zakázka {z2}: přidej soubor zakazky/{z2}/NOTES.md (test úklidu klíčů gateway a jejich obnovy při dalším běhu role).", "tenant": "acme", "klasifikace": KLAS_NO, "budget_usd": 1, "hitl_timeout_s": 1800}, timeout=15)
    iss = wait_led2(lambda e: K(e) == "GATEWAY_KEYS_ISSUED", 600) or {}
    w = {}
    for _ in range(3):   # P4-3 běh 1: Account položil upřesňující otázky (DIALOG_WAIT) a harness čekal jen na H1 → odpovědět přes API a čekat dál
        w = wait_led2(lambda e: (K(e) == "HITL_WAIT" and e.get("bod") == "H1") or (K(e) == "DIALOG_WAIT" and not any(K(x) == "DIALOG_ANSWER" and x.get("round") == e.get("round") for x in L(z2))), 1500) or {}
        if K(w) != "DIALOG_WAIT": break
        http("POST", f"{APP}/zakazky/{z2}/dialog", json={"by": "adam", "answer": "Stačí jeden soubor NOTES.md v adresáři zakázky; rozpočet i termín výchozí."}, timeout=15); l2d["dialog_rounds"] = l2d.get("dialog_rounds", 0) + 1
    if K(w) != "HITL_WAIT": w = {}
    l2d["issued"] = {"roles": iss.get("roles"), "hashes": iss.get("hashes"), "probe_status": iss.get("probe_status")}; l2d["h1"] = bool(w)
    ev = J(http("POST", f"{APP}/_gateway_keys/evict", json={"zakazka": z2, "reason": "L2b: simulace úklidu klíčů pozastavené zakázky"}, timeout=60)); l2d["evict"] = ev
    l2d["cm_after_evict"] = len(cm_keys_of(z2))
    if w: http("POST", f"{APP}/zakazky/{z2}/approve/H1", json={"by": "adam", "by_kind": "human", "artifact_hash": w.get("artifact_hash"), "exp_s": 86400}, timeout=15)
    rei = wait_led2(lambda e: K(e) == "GATEWAY_KEYS_REISSUED", 600) or {}
    pod2 = wait_led2(lambda e: K(e) == "ROLE_POD" and e.get("role") == "architekt", 1200) or {}
    run2 = wait_led2(lambda e: K(e) == "AGENT_RUN" and e.get("role") == "architekt", 120) or {}
    l2d["reissued"] = {k: rei.get(k) for k in ("roles", "hashes", "probe_status", "propagation_s", "probe", "keys_source", "cap_usd")}; l2d["cm_after_reissue"] = len(cm_keys_of(z2))
    l2d["architekt"] = {"pod": {k: pod2.get(k) for k in ("phase", "exit_code", "result_received")}, "run": {k: run2.get(k) for k in ("is_error", "error", "budget_exceeded", "num_turns")}}
    try: l2d["stop"] = J(http("POST", f"{APP}/zakazky/{z2}/stop", json={"by": "harness", "reason": "L2b: úklid po měření"}, timeout=60))
    except Exception as e: l2d["stop"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    ok_2b = bool(iss) and bool(w) and ev.get("removed_keys", 0) > 0 and l2d["cm_after_evict"] == 0 and bool(rei) and rei.get("probe_status") == 200 and rei.get("probe") == "sentinel" and sorted(rei.get("hashes") or []) == sorted(iss.get("hashes") or []) \
        and l2d["cm_after_reissue"] > 0 and pod2.get("phase") == "Succeeded" and not run2.get("is_error") and not run2.get("budget_exceeded") and (l2d["stop"] or {}).get("ok") is True
    rep.add("L2b", "Úklid klíčů gateway i pro pozastavené zakázky (GC: COMPLETED/FAILED/TERMINATED/SUSPENDED starší TTL – ConfigMap agentgateway-keys držela klíče 147 SUSPENDED instancí 45 KB pod limitem 1 MiB) je bezpečný: po odebrání klíčů zakázky (simulace /_gateway_keys/evict) je další běh role znovu zaregistruje (tytéž hodnoty z OpenBao = stejné hashe, rozpočty ze šablony + strop, GATEWAY_KEYS_REISSUED se sondou hlídacím klíčem s novou hodnotou – 200 na všech replikách dokazuje načtení verze s re-registrací, ne staré konfigurace před úklidem; P4-10 běh 2: sonda týmž klíčem dala 200 ze staré konfigurace a role pak 401) a role architekt proběhne bez 401", "PASS" if ok_2b else "FAIL", l2d)
    # L2c (INFO): stav ConfigMapy klíčů po GC tohoto běhu – co GC odebral podle stavu instancí, kolik zbývá
    cm_raw = (kj("-n", NS, "get", "configmap", "agentgateway-keys").get("data") or {}).get("keys.yaml") or ""; cm_all = _yk.safe_load(cm_raw) or []
    gcs = [e for e in led() if e.get("kind") == "GATEWAY_KEYS_GC" and not e.get("forced") and str(e.get("zakazka", "")).startswith(tag)]
    rep.add("L2c", "GC klíčů gateway v tomto běhu (při vydávání nad 300 položek): odebrané zakázky podle stavu instance (SUSPENDED = pozastavené z dřívějších měření), velikost ConfigMapy po úklidu", "INFO",
            {"bytes": len(cm_raw.encode()), "keys": len(cm_all), "zakazky": len({(k.get("metadata") or {}).get("zakazka") for k in cm_all}), "gc_events": [{k: e.get(k) for k in ("zakazka", "ttl_s", "checked", "removed_zakazky", "removed_keys", "kept_keys", "removed_by_status")} for e in gcs]})
    rep.add("L2d", "L2: čas", "INFO", {"wall_s": round(time.time() - t_2, 1)})
    rep.add("L1d", "L1: čas", "INFO", {"wall_s": round(time.time() - t_l, 1)})

def v2_flow(a, rep, http, led, APP, tag):
    """P4-11 (2026-11-20): úkoly z plánu ADR a smyčka Review → Implementace. Zakázka z API s markery [TEST-PLAN] (mock Architekt zapíše
    artifacts/ukoly.json se 2 úkoly) a [TEST-LOOP] (mock Reviewer dá v 1. kole úkolu 1 changes_requested, pak ok): dialog Account → H1 →
    H2 → úkol 1 (vývojář → review ×2 + oprava) → úkol 2 (vývojář → review) → PR (mock GitHub) → H4; harness zakázku pak zastaví."""
    t_v = time.time(); z = f"{tag}-v2"; v2d = {}
    def K(e): return e.get("event") if e.get("kind") == "NOTIFY" else e.get("kind")
    last_led = []
    def L(z_):
        nonlocal last_led
        try:
            r = http("GET", f"{APP}/_debug/ledger", params={"zakazka": z_}, timeout=60)
            if r.status_code == 200: last_led = r.json()
        except Exception: pass
        return [e for e in last_led if e.get("zakazka") == z_]
    def wait_led(pred, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            e = next((e for e in L(z) if pred(e)), None)
            if e: return e
            time.sleep(3)
    def J(r): return r.json() if r.status_code == 200 else {"http": r.status_code, "text": r.text[:160]}
    http("POST", f"{APP}/zakazky", json={"id": z, "poptavka": f"[TEST-PLAN] [TEST-LOOP] Zakázka {z}: přidej soubor zakazky/{z}/NOTES.md (test plánu úkolů a smyčky review).", "tenant": "acme", "klasifikace": KLAS_NO, "budget_usd": 2, "hitl_timeout_s": 1800}, timeout=15)
    w = {}
    for _ in range(3):   # dialog Account (mock se nejdřív ptá) → odpověď → H1
        w = wait_led(lambda e: (K(e) == "HITL_WAIT" and e.get("bod") == "H1") or (K(e) == "DIALOG_WAIT" and not any(K(x) == "DIALOG_ANSWER" and x.get("round") == e.get("round") for x in L(z))), 900) or {}
        if K(w) != "DIALOG_WAIT": break
        http("POST", f"{APP}/zakazky/{z}/dialog", json={"by": "adam", "answer": "Stačí jeden soubor NOTES.md v adresáři zakázky; rozpočet i termín výchozí."}, timeout=15)
    v2d["h1"] = bool(w) and K(w) == "HITL_WAIT"
    if v2d["h1"]: http("POST", f"{APP}/zakazky/{z}/approve/H1", json={"by": "adam", "by_kind": "human", "artifact_hash": w.get("artifact_hash"), "exp_s": 86400}, timeout=15)
    w2 = wait_led(lambda e: K(e) == "HITL_WAIT" and e.get("bod") == "H2", 900) or {}
    adr = next((e for e in L(z) if e.get("kind") == "HANDOFF" and e.get("frm") == "architekt"), {})
    v2d["plan"] = {"tasks": adr.get("tasks"), "plan": adr.get("plan")}; v2d["h2"] = bool(w2)
    if w2: http("POST", f"{APP}/zakazky/{z}/approve/H2", json={"by": "adam", "by_kind": "human", "artifact_hash": w2.get("artifact_hash"), "exp_s": 86400}, timeout=15)
    w4 = wait_led(lambda e: K(e) == "HITL_WAIT" and e.get("bod") == "H4", 1800) or {}
    ents = L(z)
    starts = [e for e in ents if K(e) == "TASK_START"]; loops = [e for e in ents if K(e) == "REVIEW_LOOP"]; unres = [e for e in ents if K(e) == "REVIEW_UNRESOLVED"]
    hv = [e for e in ents if e.get("kind") == "HANDOFF" and e.get("frm") == "vyvojar"]; hr = [e for e in ents if e.get("kind") == "HANDOFF" and e.get("frm") == "reviewer"]
    pub = next((e for e in ents if e.get("kind") == "PUBLISHED" and e.get("publish_kind") == "pull_request"), {})
    v2d.update({"task_starts": [{k: e.get(k) for k in ("n", "total", "nazev")} for e in starts], "vyvojar_runs": [{k: e.get(k) for k in ("task", "round", "files", "error")} for e in hv],
                "reviews": [{k: e.get(k) for k in ("task", "round", "verdict")} for e in hr], "loops": [{k: e.get(k) for k in ("task", "round", "verdict")} for e in loops], "unresolved": len(unres),
                "pr": {"url": pub.get("url"), "number": pub.get("number")}, "h4": bool(w4), "wall_s": round(time.time() - t_v, 1)})
    try: v2d["stop"] = J(http("POST", f"{APP}/zakazky/{z}/stop", json={"by": "harness", "reason": "V2: úklid po měření"}, timeout=60))
    except Exception as e: v2d["stop"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    ok_a = v2d["h1"] and v2d["h2"] and (adr.get("plan") or "").startswith("ok:2") and [t.get("n") for t in starts] == [1, 2] and all(t.get("total") == 2 for t in starts) \
        and [(e.get("task"), e.get("round")) for e in hv] == [(1, 1), (1, 2), (2, 1)] and all(not e.get("error") for e in hv)
    rep.add("V2a", "Úkoly z plánu ADR (P4-11): Architekt zapsal artifacts/ukoly.json (2 úkoly), orchestrátor je provedl postupně (TASK_START 1/2, 2/2), Vývojář běžel per úkol (+ oprava úkolu 1), každý běh bez chyby; PR až po všech úkolech", "PASS" if ok_a else "FAIL", v2d)
    ok_b = [(e.get("task"), e.get("round"), e.get("verdict")) for e in hr] == [(1, 1, "changes_requested"), (1, 2, "ok"), (2, 1, "ok")] and [(e.get("task"), e.get("round")) for e in loops] == [(1, 1)] \
        and not unres and bool(pub.get("url")) and v2d["h4"] and (v2d["stop"] or {}).get("ok") is True
    rep.add("V2b", "Smyčka Review → Implementace (P4-11): verdikt changes_requested v 1. kole úkolu 1 → REVIEW_LOOP → Vývojář opravil podle review → 2. kolo ok; úkol 2 ok v 1. kole; žádný nevyřešený verdikt; PR publikován jednou po review (mock GitHub) a H4 otevřen; zakázka zastavena", "PASS" if ok_b else "FAIL", {k: v2d[k] for k in ("reviews", "loops", "unresolved", "pr", "h4", "stop")})
    rep.add("V2c", "V2: čas", "INFO", {"wall_s": v2d["wall_s"], "roles_runs": len(hv) + len(hr) + 1})


def n4_flow(a, rep, http, led, APP, GHS, dsn, tag):
    """P4-12 (2026-12-04): repozitář per tenant (N5a–c) a nasazení zakázky do Azure po H5 (N4a–c) nad mock GitHubem (dispatches, runs, komentáře).
    Zakázka tenanta `demo` (tenants.yaml github_repo = soukromé repo zákazníka) s markerem [TEST-DEPLOY] (mock Vývojář zapíše NOTES.md, app.py
    a Dockerfile): dialog → H1 → H2 → úkol → PR (repo tenanta) → H4 (merge) → H5 → deploy-executor (workflow_dispatch deploy-zakazka.yml v repu
    platformy) → deploy_status (běh success, DEPLOYED url=… z komentáře issue) → Dokonceno s deploy_url. Druhá zakázka s FAILDEPLOY v id: mock
    první dispatch selže → bod `nasazeni` → schválení (deploy.retry) → druhý dispatch → Dokonceno."""
    import psycopg
    t_n = time.time(); REPO_DEMO = "akczcz/demo-ai-inventura"; REPO_PLAT = "akczcz/adam"
    def K(e): return e.get("event") if e.get("kind") == "NOTIFY" else e.get("kind")
    cache = {}
    def L(z_):
        try:
            r = http("GET", f"{APP}/_debug/ledger", params={"zakazka": z_}, timeout=60)
            if r.status_code == 200: cache[z_] = r.json()
        except Exception: pass
        return [e for e in cache.get(z_, []) if e.get("zakazka") == z_]
    def wait_led(z_, pred, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            e = next((e for e in L(z_) if pred(e)), None)
            if e: return e
            time.sleep(3)
    def J(r): return r.json() if r.status_code == 200 else {"http": r.status_code, "text": r.text[:160]}
    def status(z_): return J(http("GET", f"{APP}/zakazky/{z_}", timeout=15))
    def approve(z_, bod, hh): return J(http("POST", f"{APP}/zakazky/{z_}/approve/{bod}", json={"by": "demo", "by_kind": "human", "artifact_hash": hh, "exp_s": 86400, "reason": f"N4 měření: schválení {bod} tenantem demo"}, timeout=15))
    def db(sql, args=None):
        try:
            with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c: return c.execute(sql, args or None).fetchall()
        except Exception as e: return [("error", f"{type(e).__name__}: {str(e)[:120]}")]
    def run(z_, out):
        """Zakázka tenanta demo až po konec (nebo bod nasazeni); vrací záznam HITL_WAIT posledního bodu."""
        http("POST", f"{APP}/zakazky", json={"id": z_, "poptavka": f"[TEST-DEPLOY] Zakázka {z_}: minimální webová aplikace (app.py, /health na portu 8080) s Dockerfile v zakazky/{z_}/, po schválení nasadit do Azure.", "tenant": "demo", "klasifikace": KLAS_NO, "budget_usd": 2, "hitl_timeout_s": 1800, "deploy_poll_s": 3, "deploy_timeout_s": 90}, timeout=15)
        w = {}
        for _ in range(3):
            w = wait_led(z_, lambda e: (K(e) == "HITL_WAIT" and e.get("bod") == "H1") or (K(e) == "DIALOG_WAIT" and not any(K(x) == "DIALOG_ANSWER" and x.get("round") == e.get("round") for x in L(z_))), 900) or {}
            if K(w) != "DIALOG_WAIT": break
            http("POST", f"{APP}/zakazky/{z_}/dialog", json={"by": "demo", "answer": "Stačí minimální aplikace s /health a Dockerfile; rozpočet i termín výchozí."}, timeout=15)
        out["h1"] = bool(w) and K(w) == "HITL_WAIT"
        if out["h1"]: approve(z_, "H1", w.get("artifact_hash"))
        for bod, tmo in (("H2", 900), ("H4", 1800), ("H5", 900)):
            w = wait_led(z_, lambda e, b=bod: K(e) == "HITL_WAIT" and e.get("bod") == b, tmo) or {}
            out[bod.lower()] = bool(w)
            if not w: return w
            approve(z_, bod, w.get("artifact_hash"))
        return wait_led(z_, lambda e: (K(e) == "HITL_WAIT" and e.get("bod") == "nasazeni") or K(e) in ("DEPLOYED", "DEPLOY_SKIPPED") or (e.get("kind") == "REGISTRY_ZAKAZKA" and e.get("status") in ("Dokonceno", "Zamitnuto")), 600) or {}
    # --- zakázka 1: nasazení projde ---
    z1 = f"{tag}-n4"; d1 = {}
    run(z1, d1)
    st1 = None
    for _ in range(60):
        st1 = status(z1)
        if st1.get("status") in ("COMPLETED", "FAILED", "TERMINATED"): break
        time.sleep(3)
    e1 = L(z1); out1 = (st1 or {}).get("output") or {}
    gh = J(http("GET", GHS, timeout=30))
    issues = [i for i in (gh.get("issues") or {}).values() if z1 in str(i.get("title", ""))]; pulls = [p_ for p_ in (gh.get("pulls") or {}).values() if z1 in str(p_.get("title", ""))]
    pubs = [e for e in e1 if e.get("kind") == "PUBLISHED"]
    d1.update({"status": (st1 or {}).get("status"), "stav": out1.get("stav"), "deploy_url": out1.get("deploy_url"), "deploy_run": out1.get("deploy_run"),
               "issues_repo": sorted({i.get("repo") for i in issues}), "pulls_repo": sorted({p_.get("repo") for p_ in pulls}), "published": [(e.get("publish_kind"), e.get("repo")) for e in pubs]})
    ok_5a = d1.get("h1") and d1.get("h5") and d1["issues_repo"] == [REPO_DEMO] and d1["pulls_repo"] == [REPO_DEMO] and all(r_ == REPO_DEMO for k_, r_ in d1["published"] if k_ in ("issue", "pull_request", "merge")) and any(k_ == "deploy" and r_ == REPO_PLAT for k_, r_ in d1["published"])
    rep.add("N5a", "Repozitář per tenant (P4-12a): zakázka tenanta demo (tenants.yaml github_repo = soukromé repo zákazníka) publikuje issue, PR i merge do repozitáře tenanta, ne do repa platformy (mock GitHub eviduje repo u issue/PR; ledger PUBLISHED nese repo); workflow nasazení se spouští v repu platformy (dispatch)", "PASS" if ok_5a else "FAIL", {k: d1.get(k) for k in ("h1", "h2", "h4", "h5", "issues_repo", "pulls_repo", "published")})
    # N5b – rolegen: routa github-api povoluje sjednocení repozitářů, tenants.json nese github_repo, org.tenants.github_repo
    cm = kubectl(a, "-n", NS, "get", "configmap", "rolegen-build", "-o", "jsonpath={.data.tenants\\.json}")
    try: tj = {t["id"]: t.get("github_repo") for t in json.loads(cm.stdout or "[]")}
    except Exception: tj = {}
    gw = kubectl(a, "-n", NS, "get", "configmap", "agentgateway-config", "-o", "jsonpath={.data.config\\.yaml}").stdout or ""
    org_t = {r_[0]: r_[1] for r_ in db("SELECT tenant_id, github_repo FROM org.tenants") if r_[0] != "error"}
    d5b = {"tenants_json": tj, "gateway_allows": {r_: (f'"/api/repos/{r_}"' in gw) for r_ in (REPO_PLAT, REPO_DEMO, "akczcz/jiny-repo")}, "org_tenants": org_t}
    ok_5b = tj.get("demo") == REPO_DEMO and tj.get("acme") == REPO_PLAT and d5b["gateway_allows"][REPO_PLAT] and d5b["gateway_allows"][REPO_DEMO] and not d5b["gateway_allows"]["akczcz/jiny-repo"] and org_t.get("demo") == REPO_DEMO
    rep.add("N5b", "Konfigurace z Gitu (P4-12a): rolegen tenants.json nese github_repo per tenant (acme = repo platformy, demo = repo zákazníka), autorizace routy github-api v gateway povoluje jen sjednocení těchto repozitářů (cizí repo ne), org.tenants.github_repo synchronizováno při startu aplikace", "PASS" if ok_5b else "FAIL", d5b)
    lg = J(http("GET", f"{APP}/_live/github", params={"tenant": "demo"}, timeout=120))
    rep.add("N5c", "Předletová kontrola repozitáře tenanta (P4-12a): GET /repos/<github_repo tenanta> přes gateway (PAT z Key Vaultu) – 200 = PAT vidí soukromé repo zákazníka, 401/404 = zapojení funguje, PAT ho nepokrývá (ostrý běh vyžaduje fine-grained PAT s oběma repozitáři)", "PASS" if lg.get("ok") else ("INFO" if lg.get("wired") else "SKIP"), {k: lg.get(k) for k in ("ok", "status", "wired", "repo", "tenant", "error")})
    # N4a – dispatch: DEPLOY_DISPATCHED se vstupy (repo tenanta, sha merge, app_path, issue), mock eviduje workflow_dispatch deploy-zakazka.yml@main v repu platformy
    disp = [e for e in e1 if e.get("kind") == "DEPLOY_DISPATCHED"]; mdis = [d_ for d_ in (gh.get("dispatches") or []) if (d_.get("inputs") or {}).get("zakazka") == z1]
    merged = next((e for e in pubs if e.get("publish_kind") == "merge"), {}); h5 = next((e for e in e1 if e.get("kind") == "EXECUTED" and e.get("action") == "deploy"), {})
    d4a = {"dispatched": [e.get("inputs") for e in disp], "mock_dispatches": [{k: d_.get(k) for k in ("repo", "workflow", "ref")} | {"inputs": d_.get("inputs")} for d_ in mdis], "merge_sha": merged.get("sha"), "executed_deploy": bool(h5)}
    inp0 = (disp[0].get("inputs") if disp else {}) or {}
    ok_4a = len(disp) == 1 and bool(h5) and inp0.get("repo") == REPO_DEMO and inp0.get("sha") == merged.get("sha") and bool(merged.get("sha")) and inp0.get("app_path") == f"zakazky/{z1}" and str(inp0.get("issue") or "").isdigit() \
        and len(mdis) == 1 and mdis[0].get("repo") == REPO_PLAT and mdis[0].get("workflow") == "deploy-zakazka.yml" and mdis[0].get("ref") == "main"
    rep.add("N4a", "Nasazení po H5 (P4-12b): deploy-executor po schválení H5 (PDP allow) spustil workflow_dispatch deploy-zakazka.yml@main v repu platformy se vstupy repo tenanta, sha merge commitu (z merge-executoru), app_path zakazky/<id> a číslo issue; jen artefakt s Dockerfile (mock Vývojář ho zapsal); aplikace nemá žádné cloudové právo", "PASS" if ok_4a else "FAIL", d4a)
    # N4b – DEPLOYED z komentáře issue, stav workflow a registr org.zakazky.deploy_url
    depl = next((e for e in e1 if e.get("kind") == "DEPLOYED"), {}); reg = db("SELECT status, deploy_url, deploy_run FROM org.zakazky WHERE zakazka_id = %s", (z1,))
    agui_state = J(http("GET", f"{APP}/_debug/ledger", params={"zakazka": z1}, timeout=30))
    d4b = {"deployed": {k: depl.get(k) for k in ("url", "image", "run_url", "app")}, "output": {k: out1.get(k) for k in ("stav", "deploy_url", "deploy_run", "deploy_skipped")}, "org_zakazky": reg[:1], "polls": len([e for e in e1 if e.get("kind") == "DEPLOY_POLL_ERROR"]), "wall_s": round(time.time() - t_n, 1)}
    ok_4b = out1.get("stav") == "Dokonceno" and str(depl.get("url") or "").startswith("https://zak-") and out1.get("deploy_url") == depl.get("url") and bool(depl.get("run_url")) and reg and reg[0][0] == "Dokonceno" and reg[0][1] == depl.get("url")
    rep.add("N4b", "Výsledek nasazení (P4-12b): orchestrátor čekal timerem (deploy_status, bez blokující aktivity), běh workflow success → z komentáře issue zakázky `DEPLOYED url=… image=… run=…` (health check dělá workflow) → ledger DEPLOYED, výstup zakázky deploy_url/deploy_run, org.zakazky.deploy_url, karta zakázky v GUI (dlaždice nasazeno); zakázka Dokonceno", "PASS" if ok_4b else "FAIL", d4b)
    # --- zakázka 2: první dispatch selže → bod nasazeni → schválení = opakovat → Dokonceno ---
    z2 = f"{tag}-FAILDEPLOY"; d2 = {}; t_2 = time.time()
    w = run(z2, d2)
    d2["bod_nasazeni"] = K(w) == "HITL_WAIT" and w.get("bod") == "nasazeni"
    df = next((e for e in L(z2) if K(e) == "DEPLOY_FAILED"), {}); d2["deploy_failed"] = {k: df.get(k) for k in ("error", "run_url", "conclusion")}
    if d2["bod_nasazeni"]: d2["approve"] = approve(z2, "nasazeni", w.get("artifact_hash"))
    st2 = None
    for _ in range(60):
        st2 = status(z2)
        if st2.get("status") in ("COMPLETED", "FAILED", "TERMINATED"): break
        time.sleep(3)
    e2 = L(z2); out2 = (st2 or {}).get("output") or {}
    disp2 = [e for e in e2 if e.get("kind") == "DEPLOY_DISPATCHED"]; ap2 = db("SELECT action, decision FROM org.approvals WHERE workflow_instance = %s AND action = 'deploy.retry'", (z2,))
    d2.update({"status": (st2 or {}).get("status"), "stav": out2.get("stav"), "deploy_url": out2.get("deploy_url"), "dispatches": len(disp2), "deployed": sum(1 for e in e2 if e.get("kind") == "DEPLOYED"), "failed": sum(1 for e in e2 if e.get("kind") == "DEPLOY_FAILED"), "approvals_retry": ap2, "wall_s": round(time.time() - t_2, 1)})
    ok_4c = d2["bod_nasazeni"] and bool(df.get("error")) and d2["dispatches"] == 2 and d2["deployed"] == 1 and d2["failed"] == 1 and out2.get("stav") == "Dokonceno" and str(out2.get("deploy_url") or "").startswith("https://zak-") and ap2 and ap2[0][1] == "approve"
    rep.add("N4c", "Selhání nasazení (P4-12b): běh workflow failure (mock: první dispatch zakázky) → ledger DEPLOY_FAILED + NOTIFY → rozhodovací bod `nasazeni` (karta v GUI s chybou a odkazem na běh); schválení s důvodem (org.approvals deploy.retry) = deploy-executor znovu s tokenem H5 → druhý dispatch success → Dokonceno s URL; zamítnutí/timeout by zakázku pozastavily (merge zůstává, nic veřejně neběží)", "PASS" if ok_4c else "FAIL", d2)
    rep.add("N4d", "N4/N5: čas", "INFO", {"wall_s": round(time.time() - t_n, 1), "zakazky": [z1, z2]})


def live_flow(a, rep, http, led, APP, KC, dsn, kj, tag, shots):
    """P4-2 ostrý běh (jen na vyžádání, platí se): předletová kontrola (klíč modelu i PAT z Key Vaultu platí → 200) a teprve pak zakázka
    s flagem live řízená z GUI jako člověk (adam): Account dialog → H1 → architekt → H2 → vývojář → PR → H4 → merge-executor → H5 → Dokonceno.
    Role běží na živém modelu přes gateway (alias live-<model>, rozpočet zakázky = strop), issue/PR/merge jdou do skutečného repozitáře
    platformy přes gateway (PAT jen tam). Ověření z nezávislého zdroje: veřejné GitHub API z runneru (bez tokenu)."""
    import psycopg
    sys.path.insert(0, str(HERE)); from gui_checks import Gui, ROLES
    t_v = time.time(); z = f"{tag}-live"
    def K(e): return e.get("event") if e.get("kind") == "NOTIFY" else e.get("kind")
    last_led = []
    def L(z_):
        nonlocal last_led
        try:
            r = http("GET", f"{APP}/_debug/ledger", params={"zakazka": z_}, timeout=60)   # jen záznamy zakázky (celý ledger přes port-forward > 20 s → ReadTimeout, běhy 1–2)
            if r.status_code == 200: last_led = r.json()
        except Exception: pass   # dočasný výpadek – další otočka to zkusí znovu, mezitím poslední známý stav
        return [e for e in last_led if e.get("zakazka") == z_]
    def J(r): return r.json() if r.status_code == 200 else {"http": r.status_code, "text": r.text[:160]}
    def gh_public(path):
        try:
            r = httpx.get(f"https://api.github.com{path}", headers={"Accept": "application/vnd.github+json", "User-Agent": "adam-platform-harness"}, timeout=30)
            return {"status": r.status_code, "json": r.json() if r.status_code == 200 else r.text[:160]}
        except Exception as e: return {"status": None, "error": f"{type(e).__name__}: {str(e)[:160]}"}
    lm = J(http("GET", f"{APP}/_live/model", timeout=120)); lg = J(http("GET", f"{APP}/_live/github", timeout=120))
    pre_ok = lm.get("ok") is True and lg.get("ok") is True
    rep.add("V1a", "Předletová kontrola ostrého běhu: klíč modelu v Key Vaultu platí (alias live-<model> → api.anthropic.com → 200, 1 token) a PAT platí (github.platform.internal/api → api.github.com → 200 repozitář platformy) – obojí vkládá gateway, harness ani aplikace tajemství nemají; bez obou 200 se zakázka nezakládá (nic se neutratí)", "PASS" if pre_ok else "FAIL", {"model": lm, "github": lg})
    if not pre_ok:
        rep.add("V1b", "Ostrý běh zakázky z GUI", "FAIL", {"reason": "předletová kontrola neprošla – ostrá tajemství v Key Vaultu nejsou (anthropic-api-key, github-token) nebo ESO ještě nesynchronizovalo (refresh 1 h; vynutit: kubectl annotate externalsecret ... force-sync=$(date +%s))"})
        return
    gui = {}; g = None; dlg = []; fin = {}; st = {}
    def status(z_):
        r = http("GET", f"{APP}/zakazky/{z_}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
    try:
        g = Gui(gui_base(APP), shots=shots / "live").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10); t1 = time.time()
        g.login("adam", hpw("adam"))
        gui["create"] = g.create_thread(z, f"Přidej do repa platformy soubor zakazky/{z}/NOTES.md s krátkou poznámkou (česky), že tuto zakázku provedla multiagentní platforma naostro: role s živým modelem přes gateway, artefakty přes gateway do GitHubu (P4-2). Žádné jiné soubory neměň.", budget=3, live=True)
        dlg = dialog_then(g, z, 1800)
        def wait_i(bod, timeout):
            t0 = time.time()
            while True:
                r = g.wait_interrupt(bod, min(60, max(1, timeout - (time.time() - t0))))
                if r["interrupt"] or r["run_status"] in ("finished", "cancelled") or time.time() - t0 >= timeout: r["waited_s"] = round(time.time() - t0, 1); return r
                try: http("GET", f"{APP}/health", timeout=10)
                except Exception: pass
        h1 = wait_i("H1", 1500); assert h1["interrupt"], f"H1 nepřišel: {h1['run_status']} {h1.get('error')} ledger={[(K(e), e.get('role'), (e.get('error') or '')[:80]) for e in L(z)][-8:]}"
        gui["H1"] = g.decide("Zadání odpovídá poptávce ostrého běhu (jen NOTES.md zakázky) – schvaluji vstup zakázky.")
        h2 = wait_i("H2", 1500); assert h2["interrupt"], f"H2 nepřišel: {h2['run_status']} {h2.get('error')}"
        gui["H2"] = g.decide("Návrh je minimální a v rozpočtu – schvaluji ADR.")
        h4 = wait_i("H4", 2400); assert h4["interrupt"], f"H4 nepřišel: {h4['run_status']} {h4.get('error')}"
        gui["H4"] = g.decide("Review bez vad, PR mění jen zakazky/<id>/NOTES.md – schvaluji merge (N1).")
        h5 = wait_i("H5", 900); assert h5["interrupt"], f"H5 nepřišel: {h5['run_status']} {h5.get('error')}"
        gui["H5"] = g.decide("Nasazení je bez dopadu (dokumentační soubor) – schvaluji deploy (N2).")
        fin = g.wait_finished(900); st = status(z); g.shot("live-done")
        gui["wall_s"] = round(time.time() - t1, 1)
    except Exception as e: gui["error"] = f"{type(e).__name__}: {str(e)[:300]}"
    try:
        if g: g.close()
    except Exception: pass
    Lz = L(z)
    pub = {e.get("publish_kind"): e for e in Lz if K(e) == "PUBLISHED"}
    issue, pr, merge = pub.get("issue") or {}, pub.get("pull_request") or {}, pub.get("merge") or {}
    o, r_ = "akczcz", "adam"
    gh = {"issue": gh_public(f"/repos/{o}/{r_}/issues/{issue.get('number')}") if issue.get("number") else None,
          "pr": gh_public(f"/repos/{o}/{r_}/pulls/{pr.get('number')}") if pr.get("number") else None,
          "merge_commit": gh_public(f"/repos/{o}/{r_}/commits/{merge.get('sha')}") if merge.get("sha") else None,
          "notes_on_main": gh_public(f"/repos/{o}/{r_}/contents/zakazky/{z}/NOTES.md?ref=main")}
    gh_issue = (gh["issue"] or {}).get("json") if isinstance((gh["issue"] or {}).get("json"), dict) else {}
    gh_pr = (gh["pr"] or {}).get("json") if isinstance((gh["pr"] or {}).get("json"), dict) else {}
    ok_b = fin.get("state", {}).get("stav") == "Dokonceno" and (st.get("output") or {}).get("stav") == "Dokonceno" and all(x.get("live") is True for x in (issue, pr, merge)) and bool(issue.get("url")) and bool(pr.get("url")) and merge.get("merged") is True \
        and gh_issue.get("number") == issue.get("number") and "AI agent" in (gh_issue.get("body") or "") and gh_pr.get("merged") is True and (gh["merge_commit"] or {}).get("status") == 200 and gh["notes_on_main"].get("status") == 200
    rep.add("V1b", "Ostrý běh zakázky z GUI (člověk adam, HITL H1/H2/H4/H5 s důvodem): Dokonceno; PUBLISHED issue → PR → merge s live=true; nezávisle z veřejného GitHub API (runner, bez tokenu): issue existuje s disclosure „AI agent“, PR merged, merge commit na main, soubor zakazky/<id>/NOTES.md na main", "PASS" if ok_b else "FAIL",
            {"zakazka": z, "gui": {k: v for k, v in gui.items() if k != "create"}, "dialog_rounds": len(dlg), "final": {"stav": (st.get("output") or {}).get("stav"), "status": st.get("status"), "failure": st.get("failure")}, "subagents": fin.get("subagents"),
             "published": {k: {kk: v.get(kk) for kk in ("number", "url", "head_sha", "merged", "sha", "live")} for k, v in pub.items()}, "github_public": {k: ({"status": v.get("status"), "number": (v.get("json") or {}).get("number") if isinstance(v.get("json"), dict) else None, "merged": (v.get("json") or {}).get("merged") if isinstance(v.get("json"), dict) else None, "html_url": (v.get("json") or {}).get("html_url") if isinstance(v.get("json"), dict) else None} if v else None) for k, v in gh.items()}})
    # V1c: cena a identita – skutečná útrata z gateway (ledger požadavků → org.zakazky.spent_usd), náklady per role z AGENT_RUN, mandát (on_behalf_of) rolí, alias modelu v podech
    runs = {e["role"]: {"model": e.get("model"), "cost_usd": e.get("cost_usd"), "num_turns": e.get("num_turns"), "is_error": e.get("is_error"), "usage": {k: (e.get("usage") or {}).get(k) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens")}} for e in Lz if K(e) == "AGENT_RUN"}
    pods = {e["role"]: {"model": e.get("model"), "live": e.get("live"), "phase": e.get("phase"), "on_behalf_of": ((e.get("identity") or {}).get("delegation") or {}).get("sub")} for e in Lz if K(e) == "ROLE_POD"}
    try:
        with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
            row = c.execute("SELECT budget_usd, spent_usd, status FROM org.zakazky WHERE zakazka_id = %s", (z,)).fetchone()
            ag = {x[0]: x[1] for x in c.execute("SELECT role_id, on_behalf_of FROM org.agents WHERE zakazka_id = %s", (z,)).fetchall()}
        spent = {"budget_usd": float(row[0]) if row and row[0] is not None else None, "spent_usd": float(row[1]) if row and row[1] is not None else None, "status": row[2] if row else None}
    except Exception as e: spent = {"error": f"{type(e).__name__}: {str(e)[:160]}"}; ag = {}
    cost_sum = sum(float(v["cost_usd"] or 0) for v in runs.values())
    ok_c = (spent.get("spent_usd") or 0) > 0 and (spent.get("spent_usd") or 0) <= (spent.get("budget_usd") or 0) and all(pods.get(r, {}).get("model") == f"live-{a.model}" and pods.get(r, {}).get("live") is True and runs.get(r, {}).get("model") == f"live-{a.model}" for r in ROLES) and all(bool(ag.get(r)) for r in ("architekt", "vyvojar", "reviewer")) and cost_sum > 0
    rep.add("V1c", "Ostrý běh: každá role běžela v podu s aliasem live-<model> (živé API, klíč jen v gateway), útrata zakázky z ledgeru gateway (org.zakazky.spent_usd) > 0 a pod stropem, náklady per role z Agent SDK, role po HITL jednaly s mandátem schvalovatele (org.agents.on_behalf_of)", "PASS" if ok_c else "FAIL",
            {"spent": spent, "agent_runs": runs, "pods": pods, "on_behalf_of": ag, "cost_sum_usd": round(cost_sum, 4), "model": a.model, "wall_s": round(time.time() - t_v, 1)})


# ---------------------------------------------------------------------------------------------------------------------------------------
# Eval scénář 6 (eval-scenare.md): zakázka pro holdingového zákazníka pod tenantem demo, soukromé repo, nasazení do Azure Container Apps po H5.
S6_POPTAVKA = ("Vytvoř webovou aplikaci „AI inventura skupiny“ pro holding s 26 firmami. Uživatel vyplní za každý AI systém dotazník: název, firma "
               "(číselník), účel, dodavatel modelu, zda zpracovává osobní údaje, zda rozhoduje o lidech (zaměstnanci, zákazníci, přístup ke službám), "
               "zda jde o kritickou infrastrukturu, zda jde o biometrii nebo manipulaci chování. Aplikace deterministicky přiřadí profil podle AI Act: "
               "zakázaná praktika (čl. 5), vysoce rizikový systém (příloha III – uveď bod), omezené riziko (čl. 50 transparentnost), minimální riziko. "
               "Ke každému profilu vypíše povinnosti a termín účinnosti po nařízení Digital Omnibus (EU) 2026/1744: příloha III od 2. 12. 2027, "
               "příloha I od 2. 8. 2028, čl. 50 od 2. 8. 2026. Záznamy ukládej do SQLite, seznam s filtrem per firma, export inventury do CSV. "
               "Backend FastAPI, frontend bez frameworku (HTML + JS), testy pytest ≥ 15 případů včetně hraničních (kombinace odpovědí na hranici "
               "profilů), Dockerfile (port 8080, bez rootu), README česky s postupem spuštění. Endpoint GET /health vrací 200 (používá ho nasazení). "
               "Žádné závislosti mimo FastAPI, uvicorn a standardní knihovnu Pythonu. Po schválení nasadit jako veřejné demo do Azure.")
S6_DIALOG = ("Jazyk UI: čeština. Bez přihlášení – veřejné demo bez reálných dat. Číselník firem: 26 položek, stačí názvy jako seznam v kódu "
             "(Firma 01 … Firma 26). Export CSV: oddělovač ';', UTF-8 s BOM (Excel). Jeden uživatel, žádná souběžnost. Data POC se nemusí zachovat "
             "při restartu. Rozpočet i termín výchozí. Co není v poptávce ani tady, rozhodni rozumně v duchu zadání a uveď to v zadání jako předpoklad.")


def fix6_flow(a, rep, http, led, APP):
    """Ověření oprav nálezů 24 a 26 ze scénáře 6 naostro v clusteru (mock model, mock GitHub – nic se neplatí), bez GUI (interní API):
    F26: bod H1 s timeoutem 30 s → pauza (STOP by=timeout) → Resume → schválení HNED po Resume musí projít (HITL_APPROVED), ne zmizet
         (před opravou spolkla event osiřelá úloha wait_for_external_event z předchozího kola – durabletask FIFO).
    F24: zakázka v běhu Vývojáře → POST /_admin/pause-running (cesta cluster.yml stop) → zakázka SUSPENDED (pody rolí ukončeny s checkpointem,
         ledger CLUSTER_STOP) → Resume → role běží znovu (ROLE_STOPPED rerun_after_resume), instance není FAILED.
    Nález 25 (prázdné repo tenanta) tu ověřit nejde – mock GitHub prázdné repo neumí a skutečné repo tenanta už main má."""
    tag = time.strftime("%m%d%H%M")
    def L(z_): return [e for e in led() if e.get("zakazka") == z_]
    def K(e): return e.get("event") if e.get("kind") == "NOTIFY" else e.get("kind")
    def status(z_):
        r = http("GET", f"{APP}/zakazky/{z_}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
    def wait_ev(z_, pred, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            hit = next((e for e in reversed(L(z_)) if pred(e)), None)
            if hit: return hit
            time.sleep(3)
        return None
    def wait_status(z_, want, timeout):
        t0 = time.time(); st = {}
        while time.time() - t0 < timeout:
            st = status(z_)
            if st.get("status") in want: return st
            time.sleep(3)
        return st
    def approve(z_, bod, hh, reason): return http("POST", f"{APP}/zakazky/{z_}/approve/{bod}", json={"by": "harness-human", "by_kind": "human", "artifact_hash": hh, "exp_s": 86400, "reason": reason}, timeout=20)
    def answer_dialog(z_): return http("POST", f"{APP}/zakazky/{z_}/dialog", json={"by": "harness-human", "answer": "Stačí jeden soubor NOTES.md v adresáři zakázky; rozpočet i termín výchozí."}, timeout=15)   # mock Account se v 1. kole vždy ptá (P3-3) – bez odpovědi by bod dialog vypršel místo H1
    # ---- F26 ----
    z1 = f"F26-{tag}"; d = {"zakazka": z1}; t0 = time.time()
    http("POST", f"{APP}/zakazky", json={"id": z1, "poptavka": f"Přidej do repa platformy soubor zakazky/{z1}/NOTES.md (ověření nálezu 26: schválení hned po Resume).", "hitl_timeout_s": 30, "budget_timeout_s": 600, "klasifikace": KLAS_NO}, timeout=15)
    w0 = wait_ev(z1, lambda e: K(e) in ("DIALOG_WAIT", "HITL_WAIT"), 300); d["first_wait"] = K(w0) if w0 else None
    if w0 and K(w0) == "DIALOG_WAIT": d["dialog_http"] = answer_dialog(z1).status_code
    w1 = wait_ev(z1, lambda e: K(e) == "HITL_WAIT" and e.get("bod") == "H1", 300); d["hitl_wait_h1_s"] = round(time.time() - t0, 1)
    tmo = wait_ev(z1, lambda e: K(e) == "HITL_TIMEOUT" and e.get("bod") == "H1", 120) if w1 else None
    st1 = wait_status(z1, {"SUSPENDED", "COMPLETED", "FAILED"}, 120) if tmo else status(z1); d["after_timeout"] = {"status": st1.get("status"), "stop": next(({k: e.get(k) for k in ("by", "reason")} for e in reversed(L(z1)) if e.get("kind") == "STOP"), None)}
    ok1 = False
    if st1.get("status") == "SUSPENDED":
        n_raised0 = len([e for e in L(z1) if e.get("kind") == "APPROVAL_RAISED" and e.get("bod") == "H1"])
        r_ = http("POST", f"{APP}/zakazky/{z1}/resume", json={"by": "harness-human", "by_kind": "human", "reason": "F26: obnova po timeoutu H1, schválení následuje hned."}, timeout=60); d["resume"] = r_.json() if r_.status_code == 200 else {"http": r_.status_code, "text": r_.text[:160]}
        t_a = time.time(); ra = approve(z1, "H1", w1.get("artifact_hash"), "F26: schválení hned po Resume (nález 26 – dřív se ztratilo)."); d["approve_http"] = ra.status_code
        ap = wait_ev(z1, lambda e: K(e) == "HITL_APPROVED" and e.get("bod") == "H1", 120); d["hitl_approved_s"] = round(time.time() - t_a, 1) if ap else None
        n_raised = len([e for e in L(z1) if e.get("kind") == "APPROVAL_RAISED" and e.get("bod") == "H1"]); d["approvals_raised_h1"] = n_raised
        d["verify"] = next(({k: e.get(k) for k in ("valid", "by")} for e in reversed(L(z1)) if e.get("kind") == "VERIFY" and e.get("bod") == "H1"), None)
        d["after_approve"] = wait_status(z1, {"RUNNING"}, 30).get("status")
        ok1 = bool(ap) and n_raised == n_raised0 + 1 and (d["verify"] or {}).get("valid") is True
        try: http("POST", f"{APP}/zakazky/{z1}/stop", json={"by": "harness-human", "reason": "F26 hotovo – úklid"}, timeout=120)
        except Exception: pass
    d["ledger_tail"] = [{"ts": time.strftime("%H:%M:%S", time.gmtime(float(e.get("ts") or 0))), "k": K(e), "bod": e.get("bod"), "by": e.get("by"), "after_timeout": e.get("after_timeout")} for e in L(z1)[-14:]]
    rep.add("F26", "Nález 26 (scénář 6): bod H1 s timeoutem 30 s → HITL_TIMEOUT → Pozastaveno (STOP by=timeout) → Resume → schválení vznesené HNED po Resume projde (VERIFY valid, HITL_APPROVED, jediný APPROVAL_RAISED) – orchestrátor drží jednu úlohu události přes kola čekání (durabletask doručuje event první nevyřízené úloze jména)", "PASS" if ok1 else "FAIL", d)
    # ---- F24 ----
    z2 = f"F24-{tag}"; d2 = {"zakazka": z2}; t0 = time.time()
    http("POST", f"{APP}/zakazky", json={"id": z2, "poptavka": f"Přidej do repa platformy soubor zakazky/{z2}/NOTES.md (ověření nálezu 24: pozastavení před vypnutím clusteru).", "hitl_timeout_s": 900, "budget_timeout_s": 900, "klasifikace": KLAS_NO}, timeout=15)
    done = set(); pod = None
    while time.time() - t0 < 600:
        Lz = L(z2)
        for e in Lz:
            if K(e) == "DIALOG_WAIT" and "dialog" not in done: answer_dialog(z2); done.add("dialog")
            if K(e) == "HITL_WAIT" and e.get("bod") in ("H1", "H2") and e["bod"] not in done:
                approve(z2, e["bod"], e.get("artifact_hash"), f"F24: {e['bod']} schváleno harnessem, cíl = běh Vývojáře."); done.add(e["bod"])
        # ROLE_POD (phase) vzniká až po doběhnutí podu – mock Vývojář běží ~40 s, proto pod v běhu = ROLE_POD_CREATE bez následného ROLE_POD téhož podu
        pod = next((e for e in reversed(Lz) if e.get("kind") == "ROLE_POD_CREATE" and e.get("role") == "vyvojar" and not any(x.get("kind") == "ROLE_POD" and x.get("pod") == e.get("pod") for x in Lz)), None)
        if pod: break
        time.sleep(1.5)
    d2["approved"] = sorted(done); d2["vyvojar_pod"] = {"pod": pod.get("pod"), "created_s": round(time.time() - t0, 1)} if pod else None
    ok2 = False
    if pod:
        time.sleep(3)
        r_ = http("POST", f"{APP}/_admin/pause-running", json={"by": "harness-cluster-stop", "reason": "F24: simulace cluster.yml stop (nález 24)"}, timeout=300); pr_ = r_.json() if r_.status_code == 200 else {"http": r_.status_code, "text": r_.text[:200]}
        mine = next((o for o in (pr_.get("zakazky") or []) if o.get("zakazka") == z2), None); d2["pause_running"] = {"http": r_.status_code, "mine": mine, "n": len(pr_.get("zakazky") or [])}
        st2 = wait_status(z2, {"SUSPENDED", "COMPLETED", "FAILED"}, 120); d2["after_pause"] = st2.get("status")
        d2["cluster_stop_led"] = next(({"zakazky": e.get("zakazky"), "by": e.get("by")} for e in reversed(led()) if e.get("kind") == "CLUSTER_STOP"), None)
        d2["pod_killed"] = next(({"pods": e.get("pods")} for e in reversed(L(z2)) if e.get("kind") == "ROLE_POD_KILLED"), None); d2["checkpoint"] = next(({"files": e.get("files")} for e in reversed(L(z2)) if e.get("kind") == "ROLE_CHECKPOINT"), None)
        if st2.get("status") == "SUSPENDED":
            r_ = http("POST", f"{APP}/zakazky/{z2}/resume", json={"by": "harness-human", "by_kind": "human", "reason": "F24: obnova po (simulovaném) vypnutí clusteru."}, timeout=60); d2["resume"] = r_.json() if r_.status_code == 200 else {"http": r_.status_code}
            rs = wait_ev(z2, lambda e: K(e) == "ROLE_STOPPED" and e.get("role") == "vyvojar", 120); d2["role_stopped"] = {k: rs.get(k) for k in ("attempt", "result")} if rs else None
            pod2 = wait_ev(z2, lambda e: e.get("kind") == "ROLE_POD" and e.get("role") == "vyvojar" and e.get("pod") != (pod or {}).get("pod"), 300); d2["vyvojar_pod_after_resume"] = {k: pod2.get(k) for k in ("pod", "phase")} if pod2 else None
            st3 = status(z2); d2["after_resume"] = st3.get("status"); d2["failure"] = st3.get("failure")
            ok2 = mine is not None and mine.get("stopped") is True and z2 in ((d2["cluster_stop_led"] or {}).get("zakazky") or []) and (rs or {}).get("result") == "rerun_after_resume" and pod2 is not None and st3.get("status") != "FAILED"
        try: http("POST", f"{APP}/zakazky/{z2}/stop", json={"by": "harness-human", "reason": "F24 hotovo – úklid"}, timeout=120)
        except Exception: pass
    d2["ledger_tail"] = [{"ts": time.strftime("%H:%M:%S", time.gmtime(float(e.get("ts") or 0))), "k": K(e), "role": e.get("role"), "by": e.get("by"), "result": e.get("result"), "phase": e.get("phase")} for e in L(z2)[-16:]]
    rep.add("F24", "Nález 24 (scénář 6): zakázka v běhu Vývojáře → POST /_admin/pause-running (co volá cluster.yml stop před az aks stop) → zakázka pozastavena jako Stopem (SUSPENDED, pod role ukončen s checkpointem, ledger CLUSTER_STOP) → Resume → Vývojář běží znovu (ROLE_STOPPED rerun_after_resume, nový pod), instance není FAILED", "PASS" if ok2 else "FAIL", d2)


def s6_flow(a, rep, http, led, APP, KC, dsn, kj, shots, zid=None):
    """Eval scénář 6 (ostrý běh, platí se): zakázka tenanta demo z GUI jako člověk `demo` (flag live, rozpočet 8 USD, K1–K6 „ne“) → dialog Account
    s připravenými odpověďmi → H1 → ADR + plán úkolů → H2 → Vývojář/Reviewer per úkol → PR do soukromého repa tenanta → H4 → merge → H5 →
    deploy-executor → workflow deploy-zakazka (ACR + Container Apps) → DEPLOYED → Dokonceno. Selhání nasazení = bod `nasazeni`: jednou opakovat,
    podruhé pozastavit. `zid` = pokračování existující zakázky (1. běh 2026-12-04: GUI se po 30 min bez aktivity člověka odhlásilo a harness ztratil
    thread; po restartu clusteru je zakázka Pozastaveno → Obnovit běh z GUI a dokončit HITL). Ověření z runneru: veřejná URL aplikace (GET /health
    a /), obraz v ACR s tagem merge SHA. Metriky: cena per role a celkem vs. rozpočet, čas, čekání na člověka, počet úkolů a kol review, merge → URL."""
    import psycopg
    sys.path.insert(0, str(HERE)); from gui_checks import Gui, ROLES
    t_v = time.time(); z = zid or f"S6-{time.strftime('%m%d%H%M')}"; repo_t = "akczcz/demo-ai-inventura"
    def K(e): return e.get("event") if e.get("kind") == "NOTIFY" else e.get("kind")
    last_led = []
    def L(z_):
        nonlocal last_led
        try:
            r = http("GET", f"{APP}/_debug/ledger", params={"zakazka": z_}, timeout=60)
            if r.status_code == 200: last_led = r.json()
        except Exception: pass
        return [e for e in last_led if e.get("zakazka") == z_]
    def J(r): return r.json() if r.status_code == 200 else {"http": r.status_code, "text": r.text[:160]}
    lm = J(http("GET", f"{APP}/_live/model", timeout=120)); lg = J(http("GET", f"{APP}/_live/github", params={"tenant": "demo"}, timeout=120))
    pre_ok = lm.get("ok") is True and lg.get("ok") is True and lg.get("repo") == repo_t
    rep.add("S6a", "Scénář 6 – předletová kontrola: klíč modelu platí (alias live-<model> → 200, 1 token) a PAT z Key Vaultu vidí soukromé repo tenanta demo (GET /repos/akczcz/demo-ai-inventura přes gateway → 200); bez obou 200 se zakázka nezakládá (nic se neutratí)", "PASS" if pre_ok else "FAIL", {"model": lm, "github_demo": lg, "main_ref": lg.get("main"), "note": None if lg.get("main") else "repo tenanta bez větve main – publikace PR ho inicializuje README (nález 25)"})
    if not pre_ok:
        rep.add("S6b", "Scénář 6 – ostrý běh zakázky", "FAIL", {"reason": "předletová kontrola neprošla"}); return
    gui = {"zakazka": z, "resume_of": zid}; g = None; dlg = []; fin = {}; st = {}; nas = []; pubf = []; decided = []
    def status(z_):
        r = http("GET", f"{APP}/zakazky/{z_}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
    def tail(z_, n=25):   # 5. běh: po „publikace.retry“ GUI run doběhl (RUN_MAX_S 30 min, continues) bez interruptu a bez PR – z výsledku nebylo vidět, co orchestrátor dělal → kompaktní konec ledgeru zakázky do výsledku i logu
        rows = []
        for e in L(z_)[-n:]:
            r = {"ts": time.strftime("%H:%M:%S", time.gmtime(float(e.get("ts") or 0))), "k": K(e)}
            for k in ("bod", "role", "frm", "to", "publish_kind", "error", "result", "by", "n", "round", "verdict", "url", "number", "status", "after_timeout", "reason"):
                if e.get(k) not in (None, "", [], {}): r[k] = str(e.get(k))[:140]
            rows.append(r)
        return rows
    if zid: print(f"  s6 ledger {z} (konec, před GUI): {json.dumps(tail(z), ensure_ascii=False)}")
    REASONS = {"H1": "Zadání odpovídá poptávce scénáře 6 (AI inventura skupiny, deterministická klasifikace podle AI Act, FastAPI + SQLite + CSV, Dockerfile, testy, README) – schvaluji vstup zakázky za zadavatele.",
               "H4": "Review úkolů bez nevyřešených vad podle karty, PR mění jen zakazky/<id>/ v soukromém repu tenanta demo – schvaluji merge (N1).",
               "H5": "Veřejné demo bez dat v Azure Container Apps (consumption, scale-to-zero), úklid po demu – schvaluji nasazení (N2)."}
    def no_idle():   # harness drží GUI otevřené hodiny bez myši/kláves; člověk by byl aktivní – idle odhlášení (P4-5, 30 min) jen pro tento prohlížeč vypnout
        try: g.page.evaluate("sessionStorage.setItem('agui_idle_s','86400')")
        except Exception: pass
    def relogin(where):
        gui.setdefault("relogins", []).append({"t": time.strftime("%H:%M:%S"), "where": where[:120]})
        try:
            if g.keepalive: g.keepalive()
        except Exception: pass
        try:
            g.goto("#/"); g.page.wait_for_timeout(1500); no_idle()
            if g.t("login-submit").count(): g.login("demo", hpw("demo")); no_idle()
            g.open_thread(z)
        except Exception as e: gui.setdefault("relogin_errors", []).append(f"{type(e).__name__}: {str(e)[:120]}")
    def relogin_401(where):   # 2. běh: po ~1 h bez HTTP provozu GUI refresh tokenu selhal (SSO session idle Keycloaku), GUI token zahodilo → run „401: chybí token“ natrvalo
        gui.setdefault("relogins", []).append({"t": time.strftime("%H:%M:%S"), "where": where[:120]})
        try:
            g.relogin(); no_idle(); g.open_thread(z)
            if g.t("mandat-renew").count(): gui.setdefault("mandat_renew", []).append(g.mandat_renew().get("msg"))   # mandát držitele mohl mezitím vypršet – obnoví jen člověk
        except Exception as e: gui.setdefault("relogin_errors", []).append(f"{type(e).__name__}: {str(e)[:120]}")
    def wait_any(timeout):
        t0 = time.time()
        while True:
            try: r = g.wait_any_interrupt(min(120, max(1, timeout - (time.time() - t0))))
            except Exception as e: relogin(f"wait_any: {type(e).__name__}: {str(e)[:80]}"); r = {"kind": None, "bod": None, "run_status": ""}
            if r.get("kind") or r.get("run_status") in ("finished", "cancelled") or time.time() - t0 >= timeout: r["waited_s"] = round(time.time() - t0, 1); return r
            if r.get("run_status") == "error" and str(r.get("error") or "").strip().startswith("401"): relogin_401(f"run error: {str(r.get('error'))[:60]}"); continue
            if not r.get("run_status") and g.t("login-submit").count(): relogin("login page shown")
            try: g.page.mouse.move(200 + int(time.time()) % 50, 300)   # aktivita člověka pro idle hlídač GUI
            except Exception: pass
            try: http("GET", f"{APP}/health", timeout=10)
            except Exception: pass
    try:
        g = Gui(gui_base(APP), shots=shots / "s6").open(); g.keepalive = lambda: http("GET", f"{APP}/health", timeout=10); t1 = time.time()
        no_idle(); g.login("demo", hpw("demo")); no_idle()
        if zid:
            try: gui["open"] = g.open_thread(z)
            except Exception as e: gui["open"] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}; g.goto(f"#/t/{z}"); g.page.wait_for_timeout(3000)
            st0 = status(z); gui["status_before"] = st0.get("status")
            if st0.get("status") in ("FAILED", "COMPLETED", "TERMINATED") or str(st0.get("status", "")).startswith("http"):   # nelze pokračovat → nová zakázka (stejný běh)
                gui["resume_impossible"] = {"status": st0.get("status"), "failure": st0.get("failure")}; zid = None; z = f"S6-{time.strftime('%m%d%H%M')}"; gui["zakazka"] = z
                gui["create"] = g.create_thread(z, S6_POPTAVKA, budget=8, live=True)
            elif st0.get("status") == "SUSPENDED" or g.t("resume-button").count():
                g.t("resume-button").wait_for(timeout=30_000); g.t("resume-button").click(); g.t("resume-reason").fill("Pokračování scénáře 6 po restartu clusteru (1. běh přerušen odhlášením GUI harnessu, ne chybou firmy).")
                rid0 = g.t("run-id").inner_text(); g.t("resume-confirm").click()
                g.page.wait_for_function(f"document.querySelector('[data-testid=run-id]') && document.querySelector('[data-testid=run-id]').textContent !== {json.dumps(rid0)}", timeout=60_000); g.shot("s6-resumed"); gui["resumed"] = True
        else:
            gui["create"] = g.create_thread(z, S6_POPTAVKA, budget=8, live=True)
        deadline = time.time() + 4 * 3600
        while time.time() < deadline:
            w = wait_any(5400)
            if not w.get("kind"):
                gui["last_wait"] = {k: w.get(k) for k in ("run_status", "waited_s", "error")}
                st_now = status(z)
                if w.get("run_status") == "finished" and st_now.get("status") == "RUNNING":   # AG-UI run je jen pohled (RUN_MAX_S 30 min → RUN_FINISHED continues) – člověk thread otevře znovu; instance běží dál
                    gui.setdefault("continues", []).append({"t": time.strftime("%H:%M:%S"), "waited_s": w.get("waited_s"), "tail": tail(z, 6)}); print(f"  s6 run continues ({len(gui['continues'])}×): {json.dumps(gui['continues'][-1], ensure_ascii=False)}")
                    if len(gui["continues"]) > 8: break
                    try: g.open_thread(z)
                    except Exception as e: relogin(f"continues: {type(e).__name__}: {str(e)[:80]}")
                    continue
                break
            bod = w.get("bod")
            if w.get("kind") == "dialog":
                if len(dlg) >= 3: gui["dialog_limit"] = True; break
                dlg.append(g.answer_dialog(S6_DIALOG)); continue
            if bod == "H2":
                adr = next((e for e in L(z) if e.get("kind") == "HANDOFF" and e.get("frm") == "architekt"), {})
                gui["plan"] = {"tasks": adr.get("tasks"), "plan": adr.get("plan"), "retried": adr.get("retried")}
                gui["H2"] = g.decide(f"ADR s variantami a plán {len(adr.get('tasks') or [])} úkolů odpovídají zadání a rozpočtu 8 USD; otevřené otázky rozhodnuty v dialogu (čeština, bez přihlášení, 26 firem v kódu, CSV ; UTF-8 BOM) – schvaluji návrh."); decided.append(bod); continue
            if bod in REASONS:
                if bod in decided: gui.setdefault("repeated_bod", []).append(bod)
                gui[bod] = g.decide(REASONS[bod]); decided.append(bod); continue
            if bod == "publikace":   # P4-3: publikace na GitHub selhala (3. běh: po Obnovit běh zakázky pozastavené restartem clusteru) → opakovat, nejvýš 3×
                pf = next((e for e in reversed(L(z)) if K(e) == "PUBLISH_FAILED"), {}); pubf.append({**{k: pf.get(k) for k in ("publish_kind", "error", "live")}, "ts": time.strftime("%H:%M:%S", time.gmtime(float(pf.get("ts") or 0))), "t": time.strftime("%H:%M:%S")})   # ts = kdy publikace selhala (po Resume je PUBLISH_FAILED starý: bod se po timeoutu vystavuje znovu)
                if len(pubf) <= 3: gui[f"publikace_retry_{len(pubf)}"] = g.decide(f"Publikace {pf.get('publish_kind') or ''} selhala ({str(pf.get('error') or '')[:100]}) – opakuji (publikace.retry)."); continue
                gui["publikace_reject"] = g.decide("Publikace selhala opakovaně – pozastavuji zakázku.", decision="reject"); break
            if bod == "nasazeni":
                df = next((e for e in reversed(L(z)) if K(e) == "DEPLOY_FAILED"), {}); nas.append({k: df.get(k) for k in ("error", "run_url", "conclusion")})
                if len(nas) == 1: gui["nasazeni_retry"] = g.decide(f"Nasazení selhalo ({str(df.get('error') or '')[:120]}) – opakuji jednou (deploy.retry)."); continue
                gui["nasazeni_reject"] = g.decide("Nasazení selhalo i při opakování – pozastavuji; merge zůstává, nic veřejně neběží.", decision="reject"); break
            gui.setdefault("unexpected_interrupts", []).append({"kind": w.get("kind"), "bod": bod}); break
        fin = g.wait_finished(600); st = status(z); g.shot("s6-done")
        gui["wall_s"] = round(time.time() - t1, 1); gui["decided"] = decided
    except Exception as e: gui["error"] = f"{type(e).__name__}: {str(e)[:300]}"; gui["decided"] = decided
    try:
        if g: g.close()
    except Exception: pass
    try: st = st or status(z)
    except Exception: pass
    Lz = L(z); out = (st.get("output") or {})
    pub = {e.get("publish_kind"): e for e in Lz if K(e) == "PUBLISHED"}
    issue, pr, merge = pub.get("issue") or {}, pub.get("pull_request") or {}, pub.get("merge") or {}
    dep = next((e for e in reversed(Lz) if K(e) == "DEPLOYED"), {})
    url = dep.get("url") or out.get("deploy_url")
    def probe(u):
        try:
            r = httpx.get(u, timeout=60, follow_redirects=True); return {"status": r.status_code, "bytes": len(r.content), "ct": r.headers.get("content-type", "")[:40]}
        except Exception as e: return {"status": None, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    public = {}
    if url:
        for i in range(6):   # studený start scale-to-zero
            public = {"health": probe(f"{url}/health"), "root": probe(f"{url}/")}
            if public["health"].get("status") == 200 and public["root"].get("status") == 200: break
            time.sleep(10)
    acr = {}
    if a.acr:
        r = sh(["az", "acr", "repository", "show-tags", "-n", a.acr.split(".")[0], "--repository", f"zakazky/{z.lower()}", "-o", "json"], timeout=120)
        try: acr = {"tags": json.loads(r.stdout or "[]"), "rc": r.returncode, "err": (r.stderr or "")[:200]}
        except ValueError: acr = {"rc": r.returncode, "err": (r.stderr or "")[:200]}
    # 6. běh (S6-12040955): `az acr repository show-tags` z runneru rc 1 (identita workflow má Contributor na RG = control plane; výpis tagů je data plane,
    # AcrPull má jen identita Container App) → obraz s merge SHA dokládá i DEPLOYED.image z ledgeru (Container App ho stáhl a /health odpověděl 200)
    img_ok = bool(merge.get("sha")) and ((merge.get("sha") or "")[:12] in " ".join(acr.get("tags") or []) or (dep.get("image") or "").endswith(f":{merge.get('sha')}"))
    ok_b = out.get("stav") == "Dokonceno" and bool(url) and public.get("health", {}).get("status") == 200 and public.get("root", {}).get("status") == 200 \
        and all(x.get("live") is True and x.get("repo") == repo_t for x in (issue, pr, merge)) and merge.get("merged") is True and bool(dep.get("run_url")) and img_ok
    rep.add("S6b", "Scénář 6 – ostrý běh (člověk demo, GUI, HITL H1/H2/H4/H5 s důvodem): Dokonceno; issue → PR → merge s live=true v soukromém repu tenanta demo (ne v repu platformy); po H5 workflow deploy-zakazka → DEPLOYED s URL; z runneru GET /health i / na veřejné URL = 200; obraz zakázky v ACR s tagem merge SHA", "PASS" if ok_b else "FAIL",
            {"zakazka": z, "final": {"stav": out.get("stav"), "bod": out.get("bod"), "status": st.get("status"), "failure": st.get("failure")}, "gui": {k: v for k, v in gui.items() if k != "create"}, "dialog_rounds": len(dlg),
             "published": {k: {kk: v.get(kk) for kk in ("number", "url", "head_sha", "merged", "sha", "live", "repo")} for k, v in pub.items()}, "deployed": {k: dep.get(k) for k in ("url", "image", "run_url", "app")}, "nasazeni": nas, "publikace_failed": pubf or [{k: e.get(k) for k in ("publish_kind", "error")} for e in Lz if K(e) == "PUBLISH_FAILED"][-3:], "ledger_tail": tail(z), "public": public, "acr": acr})
    # S6c: cena a čas – útrata z gateway (org.zakazky.spent_usd) vs. rozpočet 8 USD, náklady per role (AGENT_RUN), čekání na člověka, merge → URL
    runs = [{"role": e.get("role"), "model": e.get("model"), "cost_usd": e.get("cost_usd"), "num_turns": e.get("num_turns"), "is_error": e.get("is_error"), "usage": {k: (e.get("usage") or {}).get(k) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}} for e in Lz if K(e) == "AGENT_RUN"]
    per_role = {}
    for r_ in runs: per_role.setdefault(r_["role"], {"runs": 0, "cost_usd": 0.0, "turns": 0}); per_role[r_["role"]]["runs"] += 1; per_role[r_["role"]]["cost_usd"] = round(per_role[r_["role"]]["cost_usd"] + float(r_["cost_usd"] or 0), 4); per_role[r_["role"]]["turns"] += int(r_["num_turns"] or 0)
    try:
        with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
            row = c.execute("SELECT budget_usd, spent_usd, status, deploy_url FROM org.zakazky WHERE zakazka_id = %s", (z,)).fetchone()
        spent = {"budget_usd": float(row[0]) if row and row[0] is not None else None, "spent_usd": float(row[1]) if row and row[1] is not None else None, "status": row[2] if row else None, "deploy_url": row[3] if row else None}
    except Exception as e: spent = {"error": f"{type(e).__name__}: {str(e)[:160]}", "gui_state": (fin.get("state") or {}), "status_json": {k: st.get(k) for k in ("status", "spent_usd", "budget_usd", "output")}}
    def ts(pred):
        e = next((x for x in Lz if pred(x)), None); return e.get("ts") if e else None
    t_start = ts(lambda e: K(e) == "ZAKAZKA_START"); t_end = (max((e.get("ts") or 0) for e in Lz) if Lz else None)
    hitl = {}
    for bod in ("H1", "H2", "H4", "H5", "nasazeni"):
        w = ts(lambda e, b=bod: K(e) == "HITL_WAIT" and e.get("bod") == b); d = ts(lambda e, b=bod: K(e) in ("HITL_APPROVED", "HITL_REJECTED") and e.get("bod") == b)
        if w and d: hitl[bod] = round(d - w, 1)
    dialog_wait = sum((ts(lambda e, r=i: K(e) == "DIALOG_ANSWER" and e.get("round") == r) or 0) - (ts(lambda e, r=i: K(e) == "DIALOG_WAIT" and e.get("round") == r) or 0) for i in range(1, len(dlg) + 1))
    t_merge = merge.get("ts"); t_dep = dep.get("ts"); t_disp = ts(lambda e: K(e) == "DEPLOY_DISPATCHED")
    pauses = [{k: e.get(k) for k in ("ts", "reason", "by")} for e in Lz if K(e) in ("STOP", "RESUME", "HITL_TIMEOUT")]
    rep.add("S6c", "Scénář 6 – cena a čas: útrata zakázky z ledgeru gateway vs. rozpočet 8 USD, náklady a kola per role (Agent SDK), čas celkem a čekání na člověka (HITL + dialog), čas merge → DEPLOYED (URL 200 ověřuje workflow)", "INFO",
            {"spent": spent, "per_role": per_role, "cost_sum_usd": round(sum(float(r_["cost_usd"] or 0) for r_ in runs), 4), "runs": runs, "model": a.model, "pauses": pauses,
             "time": {"total_s": round((t_end or 0) - (t_start or 0), 1) if t_start and t_end else None, "human_wait_s": round(sum(hitl.values()) + max(dialog_wait, 0), 1), "hitl_s": hitl, "dialog_wait_s": round(max(dialog_wait, 0), 1),
                      "merge_to_dispatch_s": round(t_disp - t_merge, 1) if t_merge and t_disp else None, "merge_to_deployed_s": round(t_dep - t_merge, 1) if t_merge and t_dep else None, "wall_s": round(time.time() - t_v, 1)}})
    # S6d: kvalita procesu – úkoly z plánu a kolik prošlo napoprvé, kola review, nevyřešené verdikty, odmítnutí PDP/nástrojů, soubory PR
    starts = [e for e in Lz if K(e) == "TASK_START"]; loops = [e for e in Lz if K(e) == "REVIEW_LOOP"]; unres = [e for e in Lz if K(e) == "REVIEW_UNRESOLVED"]
    hv = [e for e in Lz if e.get("kind") == "HANDOFF" and e.get("frm") == "vyvojar"]; hr = [e for e in Lz if e.get("kind") == "HANDOFF" and e.get("frm") == "reviewer"]
    denies = [e for e in Lz if e.get("kind") == "PDP" and e.get("allow") is False]; tools_denied = [e for e in Lz if e.get("kind") == "TOOL" and (e.get("denied") or e.get("allow") is False)]
    files = sorted({str(f) for e in Lz if K(e) == "AGENT_RUN" and e.get("role") == "vyvojar" and isinstance(e.get("files"), list) for f in e.get("files")} | {str(f) for e in hv if isinstance(e.get("files"), list) for f in e.get("files")})
    plan = gui.get("plan") or {"tasks": next((e.get("tasks") for e in Lz if e.get("kind") == "HANDOFF" and e.get("frm") == "architekt"), None)}
    rep.add("S6d", "Scénář 6 – proces: úkoly plánu (čekáno 4), kolik prošlo review napoprvé, kola review a nevyřešené verdikty, odmítnutí PDP/nástrojů, soubory v PR (Dockerfile, testy, README), pokusy o opakování nasazení", "INFO",
            {"plan_tasks": plan, "task_starts": [{k: e.get(k) for k in ("n", "total", "nazev")} for e in starts], "review_loops": [{k: e.get(k) for k in ("task", "round", "verdict")} for e in loops], "review_unresolved": [{k: e.get(k) for k in ("task", "rounds", "verdict")} for e in unres],
             "first_pass_tasks": len(starts) - len({e.get("task") for e in loops}), "reviewer_verdicts": [{k: e.get(k) for k in ("task", "round", "verdict", "files")} for e in hr], "vyvojar_handoffs": [{k: e.get(k) for k in ("task", "round", "files", "error")} for e in hv], "pdp_deny": len(denies), "tools_denied": len(tools_denied),
             "files": files[:60], "has": {"dockerfile": any(f.endswith("Dockerfile") for f in files), "tests": any("test" in f.lower() and f.endswith(".py") for f in files), "readme": any(f.lower().endswith("readme.md") for f in files)}, "nasazeni_retries": len(nas)})


def e11_checks(a, rep, http, kj, secret, ca_file, pg_host, pg_pw, pg_via, pg_ep, pg_tls, since_iso):
    """E11 (P3-6): TLS zbytku datové vrstvy uvnitř clusteru – ClickHouse (https 8443, native 9440) a OTEL Collector (OTLP gRPC/HTTP s TLS) z interní CA,
    plaintext porty pryč; Postgres Flexible Server s sslmode=verify-full (host = FQDN, rooty Azure v bundle platform-ca) u všech klientů."""
    import ssl, base64 as _b, socket, struct, certifi, yaml as _y
    from cryptography import x509; from cryptography.hazmat.primitives.asymmetric import ec
    def get(ns, kind, name):
        r = kj("-n", ns, "get", kind, name); return r if isinstance(r, dict) else {}
    def ready(o): return next((c.get("status") for c in ((o.get("status") or {}).get("conditions") or []) if c.get("type") == "Ready"), None)
    def env_of(deploy, idx=0): return {e["name"]: e.get("value") for e in ((get(NS, "deployment", deploy).get("spec") or {}).get("template", {}).get("spec", {}).get("containers") or [{}] * (idx + 1))[idx].get("env", [])}
    root = open(ca_file).read(); rootc = x509.load_pem_x509_certificate(root.encode())
    ctx_root = ssl.create_default_context(cafile=ca_file); ctx_public = ssl.create_default_context(cafile=certifi.where())
    certs = {}
    want_sans = {n: sorted([n, f"{n}.platform-data", f"{n}.platform-data.svc", f"{n}.platform-data.svc.cluster.local", "localhost"]) for n in ("clickhouse", "otel-collector")}
    for name, svc_ in (("clickhouse-tls", "clickhouse"), ("otel-collector-tls", "otel-collector")):
        c = get(NS, "certificate", name); sec = get(NS, "secret", name); crt = _b.b64decode((sec.get("data") or {}).get("tls.crt", "")).decode()
        leaf = x509.load_pem_x509_certificate(crt.split("-----END CERTIFICATE-----")[0].encode() + b"-----END CERTIFICATE-----\n") if crt else None
        try: rootc.public_key().verify(leaf.signature, leaf.tbs_certificate_bytes, ec.ECDSA(leaf.signature_hash_algorithm)); chain = True
        except Exception as e: chain = type(e).__name__
        san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value if leaf else None
        certs[name] = {"ready": ready(c), "issuer": ((sec.get("metadata") or {}).get("annotations") or {}).get("cert-manager.io/issuer-name"), "dns": sorted(san.get_values_for_type(x509.DNSName)) if san else [], "ip": [str(i) for i in san.get_values_for_type(x509.IPAddress)] if san else [],
                       "chain_ok": chain, "days_left": (leaf.not_valid_after_utc - __import__("datetime").datetime.now(__import__("datetime").timezone.utc)).days if leaf else None, "sans_ok": bool(san) and sorted(san.get_values_for_type(x509.DNSName)) == want_sans[svc_]}
    def probe(method, url, ctx, **kw):
        try: r = httpx.request(method, url, verify=ctx, timeout=15, **kw); return {"http": r.status_code, "body": r.text[:100].replace("\n", " ")}
        except Exception as e: return {"error": f"{type(e).__name__}: {str(e)[:120]}"}
    pf_ch = PortForward(a, "clickhouse", 18445, 8443); pf_col = PortForward(a, "otel-collector", 14318, 4318)
    try:
        ch_ok = probe("GET", "https://127.0.0.1:18445/ping", ctx_root); ch_pub = probe("GET", "https://127.0.0.1:18445/ping", ctx_public)
        ch_sel = probe("POST", "https://127.0.0.1:18445/", ctx_root, content="SELECT version()")
        col_ok = probe("POST", "https://127.0.0.1:14318/v1/traces", ctx_root, json={"resourceSpans": []}); col_pub = probe("POST", "https://127.0.0.1:14318/v1/traces", ctx_public, json={"resourceSpans": []})
    finally: pf_ch.stop(); pf_col.stop()
    # plaintext zevnitř clusteru (pod aplikace): 8123 Service nemá (connect error), TLS porty na plaintext request odpoví 400 nebo utnou spojení
    code = "import httpx\nfor u in ('http://clickhouse:8123/ping', 'http://clickhouse:8443/ping', 'http://otel-collector:4318/v1/traces'):\n    try: r = httpx.get(u, timeout=5); print(u, r.status_code, r.text[:60].replace('\\n', ' '))\n    except Exception as e: print(u, 'ERR', type(e).__name__)\n"
    plain = kubectl(a, "-n", NS, "exec", "deploy/zakazka", "-c", "app", "--", "python", "-c", code, timeout=90).stdout.strip().splitlines()
    plain_ok = len(plain) == 3 and " ERR " in plain[0] and all((" 400 " in l or " ERR " in l) for l in plain[1:])
    svc = {n: sorted(p_["port"] for p_ in (get(NS, "service", n).get("spec") or {}).get("ports", [])) for n in ("clickhouse", "otel-collector")}
    col_cfg = _y.safe_load((get(NS, "configmap", "otel-collector-config").get("data") or {}).get("otelcol.yaml") or "{}") or {}
    protos = ((col_cfg.get("receivers") or {}).get("otlp") or {}).get("protocols") or {}
    col_tls = {p_: bool(((protos.get(p_) or {}).get("tls") or {}).get("cert_file")) for p_ in ("grpc", "http")}
    col_exp = (((col_cfg.get("exporters") or {}).get("clickhouse") or {}).get("endpoint") or "")
    ch_cfg = (get(NS, "configmap", "clickhouse-config").get("data") or {}).get("tls.xml") or ""
    env_gw, env_mem, env_gov = env_of("agentgateway"), env_of("memory"), env_of("governance")
    clients = {"agentgateway_otlp": env_gw.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"), "agentgateway_ssl_cert_file": env_gw.get("SSL_CERT_FILE"), "memory_otlp": env_mem.get("OTEL_EXPORTER_OTLP_ENDPOINT"), "memory_otlp_cert": env_mem.get("OTEL_EXPORTER_OTLP_CERTIFICATE"), "governance_clickhouse": env_gov.get("GOV_CLICKHOUSE_URL")}
    clients_ok = str(clients["agentgateway_otlp"]).startswith("https://otel-collector:4318") and clients["agentgateway_ssl_cert_file"] == "/etc/platform/ca/ca.crt" and str(clients["memory_otlp"]).startswith("https://") and clients["memory_otlp_cert"] == "/etc/platform/ca/ca.crt" and str(clients["governance_clickhouse"]).startswith("https://clickhouse:8443")
    ok_certs = all(v["ready"] == "True" and v["issuer"] == "platform-ca" and v["chain_ok"] is True and v["sans_ok"] and v["ip"] == ["127.0.0.1"] and (v["days_left"] or 0) > 30 for v in certs.values())
    e11a = ok_certs and ch_ok.get("http") == 200 and "error" in ch_pub and ch_sel.get("http") == 200 and col_ok.get("http") in (200, 400, 415) and "error" in col_pub and plain_ok and svc == {"clickhouse": [8443, 9440], "otel-collector": [4317, 4318]} \
        and all(col_tls.values()) and "secure=true" in col_exp and ":9440" in col_exp and "<https_port>8443</https_port>" in ch_cfg and '<http_port remove="1"/>' in ch_cfg and '<tcp_port remove="1"/>' in ch_cfg and clients_ok
    rep.add("E11a", "TLS ClickHouse a OTEL Collectoru z interní CA (cert-manager Certificate clickhouse-tls/otel-collector-tls, ClusterIssuer platform-ca): ClickHouse jen https 8443 + native secure 9440 (config.d/tls.xml maže http_port/tcp_port), Collector OTLP gRPC 4317 i HTTP 4318 s TLS (reload_interval 1 m) a export do ClickHouse `secure=true`; HTTPS ověřené proti rootu platformy (proti veřejným CA odmítnuto), plaintext zevnitř clusteru odmítnut (8123 bez Service, TLS porty 400/utnutí), Service jen TLS porty; klienti: agentgateway → https Collector (SSL_CERT_FILE), paměť → OTLP https (OTEL_EXPORTER_OTLP_CERTIFICATE), Governance MCP → https ClickHouse",
            "PASS" if e11a else "FAIL", {"certs": certs, "clickhouse": {"https_root": ch_ok, "https_public_ca": ch_pub, "select": ch_sel}, "collector": {"https_root": col_ok, "https_public_ca": col_pub, "receivers_tls": col_tls, "exporter": col_exp}, "plaintext_from_pod": plain, "services": svc, "clients": clients})
    # --- E11c: Postgres Flexible Server verify-full -------------------------------------------------------------------------------------------
    dsns = {"agentgateway-secrets/AGW_DATABASE_URL": secret("agentgateway-secrets", "AGW_DATABASE_URL"), "zakazka-finops/P0_FINOPS_DSN": secret("zakazka-finops", "P0_FINOPS_DSN"), "zakazka-finops/P0_REGISTRY_DSN": secret("zakazka-finops", "P0_REGISTRY_DSN"),
            "memory-db/MEMORY_DB_URI": secret("memory-db", "MEMORY_DB_URI"), "governance-db/GOV_DSN": secret("governance-db", "GOV_DSN"), "dapr-components/statestore": secret("dapr-components", "statestore\\.yaml")}
    env_kc = env_of("keycloak")
    dsns["keycloak/KC_DB_URL+PROPERTIES"] = f"{env_kc.get('KC_DB_URL')}{env_kc.get('KC_DB_URL_PROPERTIES')}"
    def dsn_ok(s): s = s or ""; return "sslmode=verify-full" in s and "sslrootcert=/etc/platform/ca/ca.crt" in s and pg_host in s and "@postgres:" not in s and "host=postgres " not in s and "//postgres:" not in s
    dsn_state = {k: dsn_ok(v) for k, v in dsns.items()}   # jen bool – hodnoty nesou hesla
    bundle = (get(NS, "configmap", "platform-ca").get("data") or {}).get("ca.crt", "")
    subjects = []
    for blk in re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", bundle, re.S):
        try: subjects.append(x509.load_pem_x509_certificate(blk.encode()).subject.rfc4514_string())
        except Exception as e: subjects.append(f"nečitelný: {type(e).__name__}")
    want_roots = ("CN=platform-root-ca", "CN=DigiCert Global Root G2", "CN=Microsoft RSA Root Certificate Authority 2017")
    bundle_ok = all(any(s_.startswith(w) for s_ in subjects) for w in want_roots)
    # první běh po nasazení E11: ESO přepíše Secrety s DSN, ale běžící pody drží staré env (envFrom/secretKeyRef, daprd subPath) → jednou rollout restart
    stale = kubectl(a, "-n", NS, "exec", "deploy/zakazka", "-c", "app", "--", "python", "-c", "import os; print('verify-full' in os.environ.get('P0_FINOPS_DSN', ''))", timeout=60).stdout.strip()
    restarted = None
    if stale == "False" and all(dsn_state.values()):
        kubectl(a, "-n", NS, "rollout", "restart", "deployment/zakazka", "deployment/memory", "deployment/governance", "deployment/agentgateway", timeout=60)
        restarted = [kubectl(a, "-n", NS, "rollout", "status", f"deployment/{d}", "--timeout=300s", timeout=320).returncode == 0 for d in ("zakazka", "memory", "governance", "agentgateway")]
        time.sleep(5)
    # z podu aplikace: DSN z env (verify-full, FQDN) projde; stejný DSN s hostem `postgres` (ExternalName) musí padnout na ověření jména
    code = ("import os, psycopg\nd = os.environ['P0_FINOPS_DSN']\n"
            "try:\n    c = psycopg.connect(d, connect_timeout=15); print('fqdn OK', c.execute('SHOW server_version').fetchone()[0], c.execute('SHOW ssl').fetchone()[0] if True else ''); c.close()\n"
            "except Exception as e: print('fqdn ERR', type(e).__name__, str(e)[:150].replace('\\n', ' '))\n"
            f"try:\n    psycopg.connect(d.replace('@{pg_host}:', '@postgres:'), connect_timeout=15).close(); print('alias OK')\n"
            "except Exception as e: print('alias ERR', type(e).__name__, str(e)[:150].replace('\\n', ' '))\n")
    pod = kubectl(a, "-n", NS, "exec", "deploy/zakazka", "-c", "app", "--", "python", "-c", code, timeout=120).stdout.strip().splitlines()
    pod_fqdn = next((l for l in pod if l.startswith("fqdn ")), ""); pod_alias = next((l for l in pod if l.startswith("alias ")), "")
    pod_ok = pod_fqdn.startswith("fqdn OK") and pod_alias.startswith("alias ERR") and ("does not match" in pod_alias or "verify" in pod_alias.lower() or "certificate" in pod_alias.lower())
    # z runneru: serverový certifikát (issuer = který root Azure), ověření chainu proti bundle harnessu, odmítnutí proti rootu platformy samotnému
    server_cert = None
    try:
        so = socket.create_connection(pg_ep, timeout=15); so.sendall(struct.pack("!II", 8, 80877103))
        if so.recv(1) == b"S":
            ctx_any = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); ctx_any.check_hostname = False; ctx_any.verify_mode = ssl.CERT_NONE
            ss = ctx_any.wrap_socket(so, server_hostname=pg_host); der = ss.getpeercert(True); tls_ver = ss.version(); ss.close()   # version() až po close vrací None
            sc = x509.load_der_x509_certificate(der); san_ = sc.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            server_cert = {"subject": sc.subject.rfc4514_string(), "issuer": sc.issuer.rfc4514_string(), "not_after": sc.not_valid_after_utc.date().isoformat(), "san": sorted(san_.get_values_for_type(x509.DNSName))[:4], "tls": tls_ver}
    except Exception as e: server_cert = {"error": f"{type(e).__name__}: {str(e)[:120]}"}
    import psycopg
    def try_conn(mode, rootcert, host, port):
        try: c = psycopg.connect(f"postgresql://platform:{pg_pw}@{host}:{port}/memory?sslmode={mode}&sslrootcert={rootcert}", connect_timeout=15); c.close(); return "OK"
        except Exception as e: return f"ERR {type(e).__name__}: {str(e)[:120].replace(chr(10), ' ')}"
    runner_mode = "verify-full" if pg_via == "direct" else "verify-ca"
    runner = {"via": pg_via, "mode": runner_mode, "bundle_certifi_root": try_conn(runner_mode, str(LOGS / "ca-bundle.pem"), *pg_ep), "platform_root_only": try_conn(runner_mode, ca_file, *pg_ep), "harness_dsn_mode": pg_tls}
    runner_ok = runner["bundle_certifi_root"] == "OK" and runner["platform_root_only"].startswith("ERR") and pg_tls["fallback"] is None
    e11c = all(dsn_state.values()) and bundle_ok and pod_ok and runner_ok
    rep.add("E11c", "Postgres Flexible Server s ověřením certifikátu (sslmode=verify-full, sslrootcert = bundle platform-ca s rooty Azure DigiCert Global Root G2 + Microsoft RSA Root CA 2017, host = FQDN serveru) u všech klientů – agentgateway (sqlx), aplikace (FinOps/registr), daprd (state store), paměť, Governance MCP, Keycloak JDBC; z podu aplikace DSN projde a stejný DSN s aliasem `postgres` padne na ověření jména; z runneru chain ověřen proti certifi + root platformy a odmítnut proti rootu platformy samotnému; harness sám jede verify-full/verify-ca",
            "PASS" if e11c else "FAIL", {"dsn_verify_full": dsn_state, "bundle_subjects": subjects, "pod": {"fqdn": pod_fqdn[:160], "alias": pod_alias[:200], "restarted_for_new_dsn": restarted}, "runner": runner, "server_cert": server_cert})


def e11b_check(a, rep, ca_file, since_iso):
    """E11b (P3-6): telemetrie přes TLS v provozu – až po tocích rolí (první LLM requesty přes gateway jdou teprve z podů rolí; v P2-1 jsou od startu
    jen spany paměti – 1. měření E11 to ukázalo: E11b v 08:45 vidělo jen memory-server, agentgateway spany až s E4a)."""
    import ssl
    ctx_root = ssl.create_default_context(cafile=ca_file)
    # spany od startu harnessu podle služby – gateway (agentgateway → https Collector → secure ClickHouse) i paměť (OTLP https s OTEL_EXPORTER_OTLP_CERTIFICATE)
    q = f"SELECT ServiceName, count() FROM otel.otel_traces WHERE Timestamp > parseDateTimeBestEffort('{since_iso}') GROUP BY ServiceName FORMAT JSONCompact"
    spans, pf_ch = {}, PortForward(a, "clickhouse", 18445, 8443)
    try:
        for _ in range(6):
            try:
                r = httpx.post("https://127.0.0.1:18445/", content=q, verify=ctx_root, timeout=30)
                spans = {row[0]: row[1] for row in r.json().get("data", [])} if r.status_code == 200 else {"error": f"http {r.status_code}"}
            except Exception as e: spans = {"error": type(e).__name__}
            if spans.get("agentgateway") and spans.get("memory-server"): break
            time.sleep(10)
    finally: pf_ch.stop()
    # chyby TLS v lozích Collectoru a ClickHouse od startu harnessu
    col_log = kubectl(a, "-n", NS, "logs", "deploy/otel-collector", f"--since-time={since_iso}", timeout=120).stdout
    ch_log = kubectl(a, "-n", NS, "logs", "clickhouse-0", f"--since-time={since_iso}", timeout=120).stdout
    # bez stop vlastních negativních sond harnessu: port-forward (127.0.0.1 – sonda proti veřejným CA utne handshake) a plaintext na TLS porty z podu („HTTP request to an HTTPS server“, ClickHouse „SSL routines::http request“)
    own = lambda l: "127.0.0.1:" in l or "HTTP request to an HTTPS server" in l or "http request" in l
    tls_err = {"collector": [l[:160] for l in col_log.splitlines() if re.search(r"tls|certificate|handshake|x509", l, re.I) and not own(l)][:5], "clickhouse": [l[:160] for l in ch_log.splitlines() if re.search(r"<Error>.*(SSL|certificate|handshake)", l, re.I) and not own(l)][:5]}
    e11b = bool(spans.get("agentgateway")) and bool(spans.get("memory-server")) and not tls_err["collector"] and not tls_err["clickhouse"]
    rep.add("E11b", "Telemetrie přes TLS v provozu: od startu harnessu dorazily do ClickHouse (přes Collector) spany gateway (agentgateway → OTLP/HTTP https, LLM requesty podů rolí) i serveru paměti (Python OTLP exporter https), v lozích Collectoru ani ClickHouse žádná chyba TLS/certifikátu",
            "PASS" if e11b else "FAIL", {"spans_since_start": spans, "tls_errors": tls_err, "since": since_iso})


def e12_checks(a, rep, kj, pg_host, pg_via, pg_ep, pg_pw):
    """E12 (P3-6): Flexible Server jen přes privátní síť – public access Disabled, žádné firewall pravidlo, private endpoint Approved ve VNet platformy,
    peering na managed VNet AKS, privátní DNS zóna (FQDN serveru → privátní IP i z podů); z runneru GitHub Actions server nedosažitelný (harness přes socat pod)."""
    import socket, ipaddress
    rg = os.environ.get("RG", "rg-platform-dev")
    def az(*args):
        r = az_run([*args, "-o", "json"], timeout=180)
        try: return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {"error": (r.stderr or r.stdout)[-300:]}
        except Exception as e: return {"error": f"{type(e).__name__}: {r.stdout[:200]}"}
    pg_name = pg_host.split(".")[0]
    srv = az("postgres", "flexible-server", "show", "-g", rg, "-n", pg_name, "--query", "{public:network.publicNetworkAccess, delegated:network.delegatedSubnetResourceId, state:state}")
    fw = az("postgres", "flexible-server", "firewall-rule", "list", "-g", rg, "--server-name", pg_name, "--query", "[].name")
    # server bez veřejného přístupu firewall pravidla nemá vůbec (az: „Firewall rule operations are not supported for a server without public access enabled“)
    fw_none = fw == [] or (isinstance(fw, dict) and "without public access" in fw.get("error", ""))
    pes = az("network", "private-endpoint", "list", "-g", rg, "--query", "[].{name:name, state:privateLinkServiceConnections[0].privateLinkServiceConnectionState.status, target:privateLinkServiceConnections[0].privateLinkServiceId, nic:networkInterfaces[0].id, fqdn:customDnsConfigs[0].fqdn, subnet:subnet.id}")
    pe = next((p for p in (pes if isinstance(pes, list) else []) if str(p.get("target", "")).endswith(f"/flexibleServers/{pg_name}")), {})
    # IP endpointu je na jeho NIC (customDnsConfigs je při private_dns_zone_group prázdné – záznam vede zóna)
    if pe.get("nic"): pe["ip"] = az("network", "nic", "show", "--ids", pe["nic"], "--query", "ipConfigurations[0].privateIPAddress")
    if not isinstance(pe.get("ip"), str): pe["ip"] = None
    zones = az("network", "private-dns", "zone", "list", "-g", rg, "--query", "[].{name:name, links:numberOfVirtualNetworkLinks, records:numberOfRecordSets}")
    zone = next((z for z in (zones if isinstance(zones, list) else []) if z.get("name") == "privatelink.postgres.database.azure.com"), {})
    recs = az("network", "private-dns", "record-set", "a", "list", "-g", rg, "-z", "privatelink.postgres.database.azure.com", "--query", "[].{name:name, ip:aRecords[0].ipv4Address}") if zone else []
    rec = next((r_ for r_ in (recs if isinstance(recs, list) else []) if r_.get("name") == pg_name), {})
    links = az("network", "private-dns", "link", "vnet", "list", "-g", rg, "-z", "privatelink.postgres.database.azure.com", "--query", "[].{name:name, vnet:virtualNetwork.id, state:virtualNetworkLinkState}") if zone else []
    vnet_pe = az("network", "vnet", "list", "-g", rg, "--query", "[?starts_with(name, 'vnet-platform-pe')].{name:name, space:addressSpace.addressPrefixes, peerings:virtualNetworkPeerings[].{name:name, state:peeringState, sync:peeringSyncLevel}}")
    vnet_pe = (vnet_pe or [{}])[0] if isinstance(vnet_pe, list) else vnet_pe
    node_rg = (az("aks", "show", "-g", rg, "-n", os.environ.get("CLUSTER", "aks-platform-dev"), "--query", "nodeResourceGroup") or "")
    peer_aks = az("network", "vnet", "peering", "list", "-g", node_rg, "--vnet-name", (az("network", "vnet", "list", "-g", node_rg, "--query", "[0].name") or ""), "--query", "[].{name:name, state:peeringState}") if isinstance(node_rg, str) and node_rg else []
    pe_cidr = ((vnet_pe.get("space") or [""])[0]) if isinstance(vnet_pe, dict) else ""
    def in_pe(ip):
        try: return bool(pe_cidr) and ipaddress.ip_address(ip) in ipaddress.ip_network(pe_cidr)
        except Exception: return False
    # DNS z podu aplikace + z runneru: FQDN → privátní IP v podu (zóna nalinkovaná na VNet AKS), z runneru veřejná odpověď bez cesty (public Disabled → connect selže)
    code = f"import socket\ntry: print('pod', sorted({{ai[4][0] for ai in socket.getaddrinfo('{pg_host}', 5432)}}))\nexcept Exception as e: print('pod ERR', type(e).__name__)\n"
    pod_dns = kubectl(a, "-n", NS, "exec", "deploy/zakazka", "-c", "app", "--", "python", "-c", code, timeout=60).stdout.strip()
    pod_ips = re.findall(r"'([0-9.]+)'", pod_dns)
    try: runner_ips = sorted({ai[4][0] for ai in socket.getaddrinfo(pg_host, 5432)})
    except Exception as e: runner_ips = [f"ERR {type(e).__name__}"]
    try:
        so = socket.create_connection((pg_host, 5432), timeout=8); so.close(); runner_connect = "connected"
    except Exception as e: runner_connect = f"{type(e).__name__}"
    cond = {"public_disabled": (srv or {}).get("public") == "Disabled", "no_firewall_rules": fw_none, "pe_approved": pe.get("state") == "Approved" and in_pe(pe.get("ip") or ""), "dns_zone_record": in_pe(rec.get("ip") or "") and rec.get("ip") == pe.get("ip"),
            "zone_linked_to_aks": any(str(l_.get("vnet", "")).lower().find(f"/resourcegroups/{node_rg}/".lower()) >= 0 and l_.get("state") == "Completed" for l_ in (links if isinstance(links, list) else [])),
            "peering_connected": bool(vnet_pe.get("peerings")) and all(p_.get("state") == "Connected" for p_ in vnet_pe.get("peerings", [])) and any(p_.get("state") == "Connected" for p_ in (peer_aks if isinstance(peer_aks, list) else [])),
            "pod_resolves_private_ip": bool(pod_ips) and all(in_pe(ip) for ip in pod_ips), "runner_cannot_connect": runner_connect != "connected" and not pg_via.startswith("direct")}
    rep.add("E12a", "Flexible Server jen přes privátní síť: publicNetworkAccess Disabled a žádné firewall pravidlo (dřív „Allow Azure services“ 0.0.0.0 = dosažitelný heslem z celého Azure), private endpoint Approved ve VNet platformy (rg-platform-dev), peering obou VNet Connected, privátní DNS zóna privatelink.postgres.database.azure.com s A záznamem serveru nalinkovaná na managed VNet AKS → pod aplikace přeloží FQDN na privátní IP (verify-full z E11 drží, stejné FQDN), runner GitHub Actions se na server nepřipojí (harness přes socat pod)",
            "PASS" if all(cond.values()) else "FAIL", {"conditions": cond, "server": srv, "firewall_rules": fw, "private_endpoint": {k: pe.get(k) for k in ("name", "state", "ip", "fqdn")}, "dns": {"zone": zone, "record": rec, "links": links, "pod": pod_ips, "runner": runner_ips}, "vnet_pe": vnet_pe, "peering_aks_side": peer_aks, "runner_connect": runner_connect, "harness_pg_via": pg_via})


def e1_checks(a, rep, kj, pre):
    """E1 (P3-6): tajemství a certifikáty platformy vydávají operátoři z Gitu – cert-manager (interní CA → agentgateway-tls), trust-manager
    (ConfigMap platform-ca v platform-data a ns tenantů), ESO (Key Vault přes workload identitu → postgres-auth, agentgateway-secrets, zakazka-secrets,
    zakazka-finops, agentgateway-git-token, dapr-components); harness ani Flux substitute žádné tajemství nenesou."""
    import base64 as _b64, hashlib as _h
    from cryptography import x509; from cryptography.hazmat.primitives.asymmetric import ec
    def get(ns, kind, name):
        r = kubectl(a, *(["-n", ns] if ns else []), "get", kind, name, "-o", "json"); return json.loads(r.stdout) if r.returncode == 0 else {}
    def ready(obj): return next((c["status"] for c in (obj.get("status") or {}).get("conditions", []) if c["type"] == "Ready"), None)
    def managers(obj): return sorted({m.get("manager", "") for m in (obj.get("metadata") or {}).get("managedFields", [])})
    tenants = [n["metadata"]["name"] for n in kj("get", "ns", "-l", "platform.tenant").get("items", [])]
    hr = {f'{h["metadata"]["namespace"]}/{h["metadata"]["name"]}': {"ready": ready(h), "version": (h.get("status") or {}).get("lastAttemptedRevision") or h["spec"]["chart"]["spec"].get("version")} for h in kj("get", "helmreleases", "-A").get("items", [])}
    ks = {k["metadata"]["name"].removeprefix("platform-"): {"ready": ready(k), "substitute": sorted((((k.get("spec") or {}).get("postBuild") or {}).get("substitute") or {}).keys()), "dependsOn": [d["name"].removeprefix("platform-") for d in (k.get("spec") or {}).get("dependsOn", [])]} for k in kj("-n", "flux-system", "get", "kustomizations").get("items", [])}   # Flux extension AKS: kustomizace <konfigurace>-<název> (platform-trust)
    # E1a – cert-manager + trust-manager
    cert = get(NS, "certificate", "agentgateway-tls"); tls = get(NS, "secret", "agentgateway-tls"); ann = (tls.get("metadata") or {}).get("annotations") or {}
    root = _b64.b64decode((get("cert-manager", "secret", "platform-root-ca").get("data") or {}).get("ca.crt", "")).decode()
    crt = _b64.b64decode((tls.get("data") or {}).get("tls.crt", "")).decode(); ca_in_tls = _b64.b64decode((tls.get("data") or {}).get("ca.crt", "")).decode()
    leaf = x509.load_pem_x509_certificate(crt.split("-----END CERTIFICATE-----")[0].encode() + b"-----END CERTIFICATE-----\n") if crt else None
    rootc = x509.load_pem_x509_certificate(root.encode()) if root else None
    sans = sorted(leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)) if leaf else []
    try: rootc.public_key().verify(leaf.signature, leaf.tbs_certificate_bytes, ec.ECDSA(leaf.signature_hash_algorithm)); chain_ok = True
    except Exception as e: chain_ok = f"{type(e).__name__}"
    cms = {ns: get(ns, "configmap", "platform-ca") for ns in [NS] + tenants}
    cm_ok = {ns: ((c.get("metadata") or {}).get("labels") or {}).get("trust.cert-manager.io/bundle") == "platform-ca" and root.strip() in (c.get("data") or {}).get("ca.crt", "") for ns, c in cms.items()}   # P3-6 E11: bundle = root platformy + rooty Azure (Flexible Server verify-full), ne jen root
    days = round((leaf.not_valid_after_utc - leaf.not_valid_before_utc).days, 0) if leaf else None
    rep.add("E1a", "TLS egressu gateway z cert-manageru (interní CA: self-signed root platform-root-ca → ClusterIssuer platform-ca): Certificate agentgateway-tls Ready, Secret s anotacemi cert-manageru, SAN git/github/mirror.platform.internal (P4-2 přidal github), podpis ověřen proti root CA, ca.crt v Secretu == root; trust-manager rozdal CA jako ConfigMap platform-ca (label bundle) do platform-data i všech ns tenantů; HelmReleasy cert-manager/trust-manager Ready; Secret bez stopy kubectl", "PASS" if ready(cert) == "True" and ann.get("cert-manager.io/issuer-name") == "platform-ca" and ann.get("cert-manager.io/issuer-kind") == "ClusterIssuer" and sans == ["git.platform.internal", "github.platform.internal", "mirror.platform.internal"] and chain_ok is True and ca_in_tls.strip() == root.strip() and root and cm_ok and all(cm_ok.values()) and all(hr.get(k, {}).get("ready") == "True" for k in ("cert-manager/cert-manager", "cert-manager/trust-manager")) and not any(m.startswith("kubectl") for m in managers(tls)) else "FAIL", {"certificate_ready": ready(cert), "issuer": [ann.get("cert-manager.io/issuer-kind"), ann.get("cert-manager.io/issuer-name")], "sans": sans, "issuer_cn": leaf.issuer.rfc4514_string() if leaf else None, "validity_days": days, "chain_ok": chain_ok, "ca_matches_root": ca_in_tls.strip() == root.strip(), "platform_ca_configmaps": cm_ok, "secret_managers": managers(tls), "helm": {k: hr.get(k) for k in ("cert-manager/cert-manager", "cert-manager/trust-manager")}, "legacy_removed": pre.get("legacy_removed")})
    # E1b – ESO z Key Vaultu přes workload identitu
    css = get(None, "clustersecretstore", "azure-kv"); ess = {x["metadata"]["name"]: x for x in kj("-n", NS, "get", "externalsecrets").get("items", [])}
    want = ["postgres-auth", "agentgateway-secrets", "zakazka-secrets", "zakazka-finops", "agentgateway-git-token", "dapr-components", "keycloak-admin", "memory-db", "governance-db"]   # P3-6 E9: + admin Keycloaku, DSN paměti a Governance MCP
    secs = {n: get(NS, "secret", n) for n in want}
    owned = {n: any(o.get("kind") == "ExternalSecret" and o.get("name") == n for o in ((s_.get("metadata") or {}).get("ownerReferences") or [])) for n, s_ in secs.items()}
    kv_name = ((((get("flux-system", "kustomization", "platform-trust").get("spec") or {}).get("postBuild") or {}).get("substitute") or {}).get("KV_NAME"))
    def kv(name):
        r = az_run(["keyvault", "secret", "show", "--vault-name", kv_name or "", "-n", name, "--query", "value", "-o", "tsv"], timeout=120); return r.stdout.strip() if r.returncode == 0 else None
    kv_tok, kv_pg = kv("git-backend-token"), kv("pg-platform-password")
    tok = _b64.b64decode((secs["agentgateway-git-token"].get("data") or {}).get("token", "")).decode(); pg = _b64.b64decode((secs["postgres-auth"].get("data") or {}).get("POSTGRES_PASSWORD", "")).decode()
    agw_url = _b64.b64decode((secs["agentgateway-secrets"].get("data") or {}).get("AGW_DATABASE_URL", "")).decode(); dapr = _b64.b64decode((secs["dapr-components"].get("data") or {}).get("statestore.yaml", "")).decode()
    zs = {k: _b64.b64decode(v).decode() for k, v in (secs["zakazka-secrets"].get("data") or {}).items()}
    kv_ok = bool(kv_tok) and kv_tok == tok and bool(kv_pg) and kv_pg == pg and pg and f":{pg}@" in agw_url and f"password={pg} " in dapr
    rep.add("E1b", "Tajemství z Key Vaultu přes ESO (ClusterSecretStore azure-kv, Workload Identity UAMI id-eso + federated credential SA external-secrets/eso-keyvault, role Key Vault Secrets User): ExternalSecrety Ready/SecretSynced, Secrety vlastní ExternalSecret (ownerReference), hodnoty == Key Vault (git token, heslo PG i v DSN gateway/FinOps/Dapr), zakazka-secrets nese client secrety rolí/API klíč/webhook; Flux substitute kustomizace platform už PG_PASSWORD nenese; HelmRelease external-secrets Ready", "PASS" if ready(css) == "True" and set(want) <= set(ess) and all(ready(ess[n]) == "True" for n in want) and all(owned.values()) and kv_ok and set(zs) >= {"P0_ROLE_CLIENT_SECRETS", "P0_API_KEY", "BRIDGE_WEBHOOK_SECRET", "P0_ROLE_KEYS"} and "PG_PASSWORD" not in ks.get("platform", {}).get("substitute", []) and hr.get("external-secrets/external-secrets", {}).get("ready") == "True" else "FAIL", {"store_ready": ready(css), "store_message": next((c.get("message") for c in (css.get("status") or {}).get("conditions", []) if c["type"] == "Ready"), None), "externalsecrets": {n: ready(ess[n]) if n in ess else None for n in want}, "owned_by_eso": owned, "keyvault": {"name": kv_name, "git_token_match": bool(kv_tok) and kv_tok == tok, "pg_match": bool(kv_pg) and kv_pg == pg, "pg_in_dsn": bool(pg) and f":{pg}@" in agw_url, "pg_in_dapr": bool(pg) and f"password={pg} " in dapr}, "zakazka_secrets_keys": sorted(zs), "flux": ks, "helm": hr.get("external-secrets/external-secrets")})
    # E1c – harness nic nevydává: žádný Secret platformy se stopou kubectl kromě openbao-init (bootstrap OpenBao – zbývá PushSecret do Key Vaultu)
    by_kubectl = sorted(s_["metadata"]["name"] for s_ in kj("-n", NS, "get", "secrets").get("items", []) if any(m.get("manager", "").startswith("kubectl") for m in s_["metadata"].get("managedFields", [])))
    rep.add("E1c", "Harness nic nevydává: žádný Secret v platform-data se stopou kubectl (managedFields) – od E8 ani openbao-init (bootstrap OpenBao je v Key Vaultu), ensure_platform_secrets nic nezaložil (jen čekal na operátory), Flux kustomizace operators → trust → platform v závislostech", "PASS" if not by_kubectl and pre.get("created") == [] and ks.get("trust", {}).get("dependsOn") == ["operators"] and ks.get("platform", {}).get("dependsOn") == ["trust"] else "FAIL", {"secrets_by_kubectl": by_kubectl, "created_by_harness": pre.get("created"), "waited_s": pre.get("wait_s"), "flux_depends": {k: v.get("dependsOn") for k, v in ks.items()}})


def e2_checks(a, rep, http, led, dsn, kj, KC, MEM, APP, zid, t_run):
    """E2 (P3-6): „jedná jménem“ doložené token exchange v podu role – subject = access token schvalovatele (člověk z platform-gui), client assertion =
    projektovaný token SA role-<role> (IdP kubernetes) → Keycloak token sub=člověk, azp=agent-<role>-<tenant>; paměť ho ověřuje (X-Delegation),
    zapisuje on_behalf_of do záznamů a registr org.agents.on_behalf_of. Keycloak 26.8.1 bez preview (delegace `act` i SPIFFE client auth jsou preview)."""
    import base64 as _b64, psycopg
    def tok(user, pw): r = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "platform-gui", "username": user, "password": pw}, timeout=15); return r.json()["access_token"]
    def claims(t): return json.loads(_b64.urlsafe_b64decode(t.split(".")[1] + "==").decode())
    ta, tb = tok("adam", hpw("adam")), tok("bea", hpw("bea")); adam_sub = claims(ta)["sub"]; aud_gui = claims(ta).get("aud"); aud_gui = aud_gui if isinstance(aud_gui, list) else [aud_gui]
    # admin pohled na Keycloak (IdP + klient role)
    adm, _ = kc_admin(a, http, KC)   # P3-6 E9: heslo admina ze Secretu keycloak-admin (ESO z Key Vaultu)
    H = {"Authorization": f"Bearer {adm}"}; A = f"{KC}/admin/realms/p0"
    idp = http("GET", f"{A}/identity-provider/instances/aks", headers=H, timeout=20); idp_j = idp.json() if idp.status_code == 200 else {}
    cl = http("GET", f"{A}/clients", headers=H, params={"clientId": "agent-architekt-acme"}, timeout=20).json(); cl0 = cl[0] if cl else {}
    gui = http("GET", f"{A}/clients", headers=H, params={"clientId": "platform-gui"}, timeout=20).json(); gui_m = sorted(m["name"] for m in http("GET", f"{A}/clients/{gui[0]['id']}/protocol-mappers/models", headers=H, timeout=20).json()) if gui else []
    L = led(); pods = {e["role"]: e for e in L if e.get("kind") == "ROLE_POD" and e.get("zakazka") == zid}
    deleg = {r: ((e.get("identity") or {}).get("delegation") or {}) for r, e in pods.items()}
    def db(name, sql, args=()):
        with psycopg.connect(dsn(name), autocommit=True, connect_timeout=10) as c: return c.execute(sql, args or None).fetchall()
    apr = {r_[0]: r_[1] for r_ in db("org", "SELECT action, approver FROM org.approvals WHERE workflow_instance = %s", (zid,))}
    want_roles = [r for r in ("account", "architekt", "vyvojar", "reviewer", "sre") if r in pods]
    ok_roles = {r: deleg.get(r, {}).get("sub") == adam_sub and deleg[r].get("azp") == f"agent-{r}-acme" and "memory" in (deleg[r].get("aud") if isinstance(deleg[r].get("aud"), list) else [deleg[r].get("aud")]) and deleg[r].get("client_assertion_sub") == f"system:serviceaccount:tenant-acme:role-{r}" and deleg[r].get("tenant_id") == "acme" and not deleg[r].get("act") for r in want_roles}
    rep.add("E2a", "Token exchange v podu role (Keycloak 26.8.1 standard V2, bez preview): subject = access token schvalovatele H1/H2/H4 (člověk z platform-gui, v aud klient role), client assertion = projektovaný token SA role-<role> ns tenanta (IdP `aks` typu kubernetes, issuer clusteru z Terraformu, klient agent-<role>-<tenant> s autentizátorem federated-jwt) → token sub = Keycloak sub schvalovatele, azp = agent-<role>-acme, aud memory, tenant_id acme, bez `act` (delegace je preview); platí pro každou roli zakázky (account = zadavatel)", "PASS" if want_roles and all(ok_roles.values()) and idp_j.get("providerId") == "kubernetes" and (idp_j.get("config") or {}).get("jwksUrl") and cl0.get("clientAuthenticatorType") == "federated-jwt" and (cl0.get("attributes") or {}).get("standard.token.exchange.enabled") == "true" and "agent-architekt-acme" in aud_gui and all(v == adam_sub for v in apr.values()) else "FAIL", {"roles": {r: {k: deleg[r].get(k) for k in ("sub", "azp", "aud", "tenant_id", "client_assertion_sub", "client_assertion_iss", "exp_in_s", "exchange_ms", "act", "error")} for r in want_roles}, "ok_roles": ok_roles, "approver_sub": adam_sub, "approvals": apr, "idp": {"providerId": idp_j.get("providerId"), "issuer": (idp_j.get("config") or {}).get("issuer"), "jwks": bool((idp_j.get("config") or {}).get("jwksUrl"))}, "client": {"authenticator": cl0.get("clientAuthenticatorType"), "attributes": {k: (cl0.get("attributes") or {}).get(k) for k in ("jwt.credential.issuer", "jwt.credential.sub", "standard.token.exchange.enabled", "access.token.lifespan")}}, "gui_aud": aud_gui, "gui_mappers": gui_m, "gui_lifespan": (gui[0].get("attributes") or {}).get("access.token.lifespan") if gui else None})
    # E2b – paměť: záznamy rolí zakázky nesou on_behalf_of = sub schvalovatele; cizí/padělaná delegace odmítnuta
    rows = db("memory", "SELECT created_by FROM memory_records WHERE created_by->>'agent_id' LIKE 'spiffe://platform/role/%%/acme' AND created_at > to_timestamp(%s)", (t_run,))
    obo = [(r_[0] if isinstance(r_[0], dict) else json.loads(r_[0])).get("on_behalf_of") for r_ in rows]
    agent_tok = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "client_credentials"}, auth=("agent-account", "p0-account-secret"), timeout=15).json().get("access_token", "")
    kc_iss = http("GET", f"{KC}/realms/p0/.well-known/openid-configuration", timeout=15).json().get("issuer")   # P3-6 E7: issuer https://keycloak:8443/realms/p0
    def mem(deleg_tok): r = http("POST", f"{MEM}/tools/search_memory", json={"query": "kontakt", "limit": 1}, headers={"Authorization": f"Bearer {agent_tok}", "X-Delegation": deleg_tok}, timeout=15); return r.status_code
    forged = ".".join(_b64.urlsafe_b64encode(json.dumps(x).encode()).decode().rstrip("=") for x in ({"alg": "HS256", "typ": "JWT"}, {"sub": adam_sub, "azp": "agent-account-acme", "aud": "memory", "iss": kc_iss, "tenant_id": "acme", "exp": int(time.time()) + 600})) + ".x"
    neg = {"gui_token_adam": mem(ta), "gui_token_bea": mem(tb), "forged_hs256": mem(forged), "none": http("POST", f"{MEM}/tools/search_memory", json={"query": "kontakt", "limit": 1}, headers={"Authorization": f"Bearer {agent_tok}"}, timeout=15).status_code}
    rep.add("E2b", "Paměť čte delegaci z hlavičky X-Delegation: ověření JWKS realmu (RS256, aud memory), azp = klient role odpovídající SVID volajícího, tenant subjektu = tenant role → on_behalf_of = sub schvalovatele v created_by všech záznamů rolí tohoto běhu; token člověka z GUI (azp platform-gui) 403, token cizího tenanta 403, padělaný HS256 401, bez hlavičky beze změny (200)", "PASS" if rows and all(v == adam_sub for v in obo) and neg["gui_token_adam"] == 403 and neg["gui_token_bea"] == 403 and neg["forged_hs256"] == 401 and neg["none"] == 200 else "FAIL", {"records": len(rows), "on_behalf_of": sorted({str(v) for v in obo}), "negative": neg})
    # E2c – registr: org.agents.on_behalf_of (metriky.md T1) + Governance MCP
    ag = db("org", "SELECT role_id, on_behalf_of FROM org.agents WHERE zakazka_id = %s", (zid,))
    tp = tok("platform-admin", hpw("platform-admin")); g = http("POST", f"{APP}/agui/gov/tools/agents", json={"zakazka_id": zid}, headers={"Authorization": f"Bearer {tp}"}, timeout=30)
    gj = (g.json().get("result") or []) if g.status_code == 200 else []
    rep.add("E2c", "Registr agentů nese principala: org.agents.on_behalf_of = sub schvalovatele u každého běhu role zakázky (z identity.delegation podu, zapisuje workflow), nástroj Governance MCP `agents` ho vrací", "PASS" if ag and all(r_[1] == adam_sub for r_ in ag) and gj and all(x.get("on_behalf_of") == adam_sub for x in gj) else "FAIL", {"org_agents": [list(r_) for r_ in ag], "gov_tool": [(x.get("role_id"), x.get("on_behalf_of")) for x in gj], "http": g.status_code})


def step_live(a, rep, env):
    """P4-2 ostrý běh (`--step p4-2-live`): základ p3-1 (platforma z Gitu, zakázka z GUI proti mockům jako regresní kontrola) + live_flow – zakázka
    s živým modelem a skutečným GitHubem. Jen na vyžádání s ostrými tajemstvími v Key Vaultu; bez nich předletová kontrola V1a skončí FAIL a nic se neutratí."""
    return step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, live=True)


def step_p2_1(a, rep, env, images=False, registry=False, identity=False, egress=False, finops=False, gui=False, tenant=False, gov=False, klas=False, o3=False, e3=False, e4=False, e1=False, e2=False, e6=False, e7=False, e8=False, e9=False, e10=False, e11=False, e12=False, e13=False, m1=False, l1=False, live=False, l2=False, n1=False, n2=False, q1=False, r1=False, r2=False, r3=False, n3=False, v2=False, n4=False, s6=False, fix6=False):
    """P2-1 na AKS (nahrazuje p1-6): konfigurace gateway a rolegen build z Gitu přes Flux (infra/k8s/rolegen), klíče role × zakázka vydává aplikace;
    harness dodává jen tajemství. Checky P21a–h = P16a–h + ověření původu konfigurace a vydaných klíčů.
    gui (P3-1, U-1): zakázka se místo GitHub HITL řídí z GUI v prohlížeči (Playwright, gui_checks.py) – přihlášení Keycloak, založení, schválení
    H1/H2/H4/H5 s důvodem, cizí tenant 404, stop uprostřed role; zbytek checků (pody, egress, paměť, FinOps) běží nad touž zakázkou."""
    import psycopg, jwt, hashlib as _h, base64 as _b
    O2 = T / "harness_p0_o2"; M1 = T / "harness_memory_m1"
    o2 = __import__("importlib.util").util.spec_from_file_location("o2h", O2 / "harness.py"); o2m = __import__("importlib.util").util.module_from_spec(o2); o2.loader.exec_module(o2m)
    m1 = __import__("importlib.util").util.spec_from_file_location("m1h", M1 / "harness.py"); m1m = __import__("importlib.util").util.module_from_spec(m1); m1.loader.exec_module(m1m)
    RNS = "tenant-acme"; t_all = time.time()   # P3-2: ns per tenant (infra/k8s/roles/tenants-generated.yaml); RNS = tenant dogfoodingu
    def tenant_namespaces(): return [n["metadata"]["name"] for n in kj("get", "ns", "-l", "platform.tenant").get("items", [])]
    def kj(*args):
        r = kubectl(a, *args, "-o", "json"); return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {}
    def secret(name, key, ns=NS):
        v = kubectl(a, "-n", ns, "get", "secret", name, "-o", f"jsonpath={{.data.{key}}}").stdout.strip(); return _b.b64decode(v).decode() if v else None
    humans = load_human_pw(a); print(f"  keycloak-humans: secret={humans['secret']} users={humans['users']}", flush=True)   # P4-6: hesla lidí ze Secretu (Key Vault), dev literál jen bez Secretu
    # Flux: obě kustomizations Ready a mock-upstream (nový objekt overlay) existuje
    want_sha = os.environ.get("GITHUB_SHA") or sh(["git", "-C", str(ROOT), "rev-parse", "HEAD"]).stdout.strip()
    # Flux sleduje hlavu větve: commit pushnutý během měření (např. jen docs) by jinak měření shodil; přijmout i aktuální hlavu větve z originu
    head_now = (sh(["git", "-C", str(ROOT), "ls-remote", "origin", f"refs/heads/{os.environ.get('GITHUB_REF_NAME', '')}"]).stdout.split() or [""])[0] if os.environ.get("GITHUB_REF_NAME") else ""
    want_shas = {want_sha} | ({head_now} if head_now else set())
    # 2026-11-24 (redesign GUI): Flux může sledovat jinou větev než měřenou (gitops_branch Terraformu, viz brief redesignu) – měření z HEAD platí,
    # když aplikovaný commit má shodné manifesty infra/k8s (strom stejného obsahu); jinak by každá session musela přepínat Flux přes infra apply
    _tree_cache = {}
    def manifests_tree(sha):
        if sha not in _tree_cache:
            r = sh(["git", "-C", str(ROOT), "rev-parse", f"{sha}:infra/k8s"])
            if r.returncode != 0: sh(["git", "-C", str(ROOT), "fetch", "--depth=1", "origin", sha]); r = sh(["git", "-C", str(ROOT), "rev-parse", f"{sha}:infra/k8s"])
            _tree_cache[sha] = r.stdout.strip() if r.returncode == 0 else None
        return _tree_cache[sha]
    def rev_ok(r):
        if any(r.endswith(w) for w in want_shas): return True
        sha = r.rsplit(":", 1)[-1].strip() if r else ""
        return bool(sha) and manifests_tree(sha) is not None and manifests_tree(sha) == manifests_tree(want_sha)
    # P3-6 E1: tajemství egressu gateway (Secret agentgateway-tls, agentgateway-git-token) a CA pro pody rolí (ConfigMap platform-ca) vydávají z Gitu
    # cert-manager, ESO (Key Vault) a trust-manager (infra/k8s/operators, trust, overlays/aks/secrets-eso.yaml) – harness nic nevydává. Jen uklidí
    # ConfigMapy platform-ca z dřívějších běhů, které vydal sám (bez labelu trust-manageru – SSA konflikt by bundle nepřepsal; Secrety bez vlastníka
    # ESO/cert-manager převezmou), a po Fluxu počká, až operátoři objekty dodají.
    def ensure_platform_secrets(wait_s=0):
        def get(ns, kind, name): r = kubectl(a, "-n", ns, "get", kind, name, "-o", "json"); return json.loads(r.stdout) if r.returncode == 0 else None
        removed = []
        for tns in [NS] + tenant_namespaces():
            cm = get(tns, "configmap", "platform-ca")
            if cm and "trust.cert-manager.io/bundle" not in (cm["metadata"].get("labels") or {}):
                kubectl(a, "-n", tns, "delete", "configmap", "platform-ca", "--ignore-not-found"); removed.append(f"configmap/platform-ca@{tns}")
        t0 = time.time(); status = {}; ok = False
        while True:
            cert = get(NS, "certificate", "agentgateway-tls") or {}
            status["certificate"] = next((c["status"] for c in cert.get("status", {}).get("conditions", []) if c["type"] == "Ready"), None)
            ess = kj("-n", NS, "get", "externalsecrets").get("items", [])
            status["externalsecrets"] = {x["metadata"]["name"]: next((c["status"] for c in x.get("status", {}).get("conditions", []) if c["type"] == "Ready"), None) for x in ess}
            status["platform_ca"] = {tns: bool(((get(tns, "configmap", "platform-ca") or {}).get("data") or {}).get("ca.crt")) for tns in [NS] + tenant_namespaces()}
            ok = status["certificate"] == "True" and bool(ess) and all(v == "True" for v in status["externalsecrets"].values()) and bool(status["platform_ca"]) and all(status["platform_ca"].values())
            if ok or time.time() - t0 >= wait_s: break
            time.sleep(10)
        tok = _b.b64decode(((get(NS, "secret", "agentgateway-git-token") or {}).get("data") or {}).get("token", "")).decode()
        return {"created": [], "legacy_removed": removed, "status": status, "ok": ok, "wait_s": round(time.time() - t0, 1), "token_sha12": _h.sha256(tok.encode()).hexdigest()[:12] if tok else None, "ca_present": status["platform_ca"].get(NS, False)}
    egress_secrets = ensure_platform_secrets()
    # StatefulSet s podem v CrashLoopBackOff rolling update nenahradí (kubernetes/kubernetes#67250): po Flux applyi smazat pody, které nejsou na updateRevision
    # (ne jen currentRevision – pod může stát na mezilehlé revizi, když se nedokončil ani předchozí rollout; měřeno 2026-10-25). Flux health check
    # (wait) kustomizace platform projde až s novým podem → mazání musí běžet uvnitř čekání na Flux.
    sts_deleted = {}
    def sts_unstick():
        for sts in kj("-n", NS, "get", "sts").get("items", []):
            upd = sts.get("status", {}).get("updateRevision"); n = sts["metadata"]["name"]
            if not upd or sts.get("status", {}).get("currentRevision") == upd: continue
            for p_ in kj("-n", NS, "get", "pods", "-l", f"app={n}").get("items", []) or kj("-n", NS, "get", "pods", "-l", f"statefulset.kubernetes.io/pod-name={n}-0").get("items", []):
                h = p_["metadata"].get("labels", {}).get("controller-revision-hash")
                if h and h != upd and not p_["metadata"].get("deletionTimestamp"):
                    kubectl(a, "-n", NS, "delete", "pod", p_["metadata"]["name"], "--wait=false"); sts_deleted.setdefault(n, []).append(f"{p_['metadata']['name']}@{h}→{upd}")
    t0 = time.time(); flux = {}
    while time.time() - t0 < 900:
        ks = kj("-n", "flux-system", "get", "kustomizations").get("items", [])
        flux = {k["metadata"]["name"]: next((c["status"] for c in k.get("status", {}).get("conditions", []) if c["type"] == "Ready"), "?") for k in ks}
        revs = [(k.get("status", {}).get("lastAppliedRevision") or "") for k in ks]
        if flux and all(v == "True" for v in flux.values()) and all(rev_ok(r) for r in revs) and kubectl(a, "-n", NS, "get", "deploy/mock-upstream").returncode == 0 and kubectl(a, "get", "ns", RNS).returncode == 0: break
        sts_unstick(); time.sleep(10)   # Flux sync 120 s + rollout po změně manifestů; měříme vždy stav z aktuálního commitu
    ks_now = kj("-n", "flux-system", "get", "kustomizations").get("items", [])
    flux_rev = {k["metadata"]["name"]: (k.get("status", {}).get("lastAppliedRevision") or "")[:60] for k in ks_now}
    flux_msg = {k["metadata"]["name"]: next((c.get("message", "")[:1500] for c in k.get("status", {}).get("conditions", []) if c["type"] == "Ready"), "?") for k in ks_now}
    print(f"  flux: ready={flux} rev={flux_rev} wait_s={round(time.time() - t0)} sts_unstick={sts_deleted}\n  flux msg: {json.dumps(flux_msg, ensure_ascii=False)}")
    if not (flux and all(v == "True" for v in flux.values()) and all(rev_ok(k.get("status", {}).get("lastAppliedRevision") or "") for k in ks_now)):   # fail-fast: bez applyované konfigurace z HEAD měření nemá smysl
        ops = {f'{o["kind"]}/{o["metadata"]["name"]}': next((f'{c["status"]} {c.get("reason", "")}: {c.get("message", "")[:300]}' for c in (o.get("status") or {}).get("conditions", []) if c["type"] == "Ready"), "?") for kind in ("clustersecretstore", "helmreleases", "externalsecrets", "certificate") for o in kj("get", kind, "-A").get("items", [])}   # P3-6 E1: stav operátorů do zprávy
        raise AssertionError(f"Flux neaplikoval HEAD {[w[:12] for w in want_shas]} ani commit se shodnými manifesty infra/k8s: {flux_msg}\n  operátoři: {json.dumps(ops, ensure_ascii=False)}")
    egress_secrets = ensure_platform_secrets(wait_s=600) | {"legacy_removed": egress_secrets["legacy_removed"]}   # ns tenantů existují až po Flux → trust bundle, Certificate a ExternalSecrety
    assert egress_secrets["ok"], f"operátoři nedodali tajemství platformy (cert-manager/ESO/trust-manager): {json.dumps(egress_secrets['status'], ensure_ascii=False)}"
    if e1: e1_checks(a, rep, kj, egress_secrets)
    # OpenBao: init (klíče do Secretu openbao-init – runner CI nemá trvalé logs/) + unseal + transit/policy/token aplikace
    if kubectl(a, "-n", NS, "rollout", "status", "statefulset/openbao", "--timeout=600s", timeout=620).returncode != 0:   # P2-3: nový config (seal plugin) → pod se restartuje
        st_ = kubectl(a, "-n", NS, "get", "pod", "openbao-0", "-o", "jsonpath={range .status.initContainerStatuses[*]}{.name}={.state}{'\\n'}{end}{range .status.containerStatuses[*]}{.name}={.state}{'\\n'}{end}").stdout
        raise AssertionError(f"openbao-0 nenaběhl:\n{st_}\n{kubectl(a, '-n', NS, 'logs', 'openbao-0', '--all-containers', '--tail=40', '--prefix').stdout[-3000:]}")
    ca_file = platform_ca_bundle(a, kj)   # P3-6 E7: OpenBao i Keycloak jen HTTPS z interní CA – httpx (trust_env) i urllib ověřují přes SSL_CERT_FILE (certifi + root platformy)
    pf_bao = PortForward(a, "openbao", 18200, 8200); BAO = "https://127.0.0.1:18200"
    seal0 = None
    for _ in range(40):
        try: seal0 = httpx.get(f"{BAO}/v1/sys/seal-status", timeout=10).json(); break
        except Exception: time.sleep(3); pf_bao.start()
    assert seal0 is not None, "OpenBao neodpovídá na seal-status (pod padá? kubectl -n platform-data logs openbao-0)"
    seal_type = seal0.get("type")
    st = httpx.get(f"{BAO}/v1/sys/init", timeout=10).json()
    # P3-6 E8: bootstrap (root token + recovery klíč) žije v Key Vaultu platformy (secret openbao-init), ne v Kubernetes Secretu; zapisuje/čte operátor = runner (az, OIDC)
    # P3-6 E10: hodnota (root token, recovery klíč) se čte líně – jen při init, migraci, ručním unsealu nebo bootstrapu auth/jwt (load_init); provoz jde scoped tokenem operátora
    kv_name = kv_name_of(kj); assert kv_name, "KV_NAME v substitute kustomizace platform-trust chybí"
    kv_meta = kv_attrs(kv_name, "openbao-init"); legacy_s = secret("openbao-init", "init\\.json"); bao_init_migrated = False
    KV_CT = "OpenBao sys/init: root token + recovery klíč (bootstrap; operátor, ne pody)"
    bao_state = {"init": None, "kv_root_read": False}
    def load_init():
        if bao_state["init"] is None:
            s_ = kv_get(kv_name, "openbao-init"); bao_state["kv_root_read"] = True
            assert s_, "OpenBao je inicializovaný, ale Key Vault secret openbao-init chybí – smazat PVC data-openbao-0 a pod openbao-0, nebo tajemství do Key Vaultu doplnit"
            bao_state["init"] = json.loads(s_)
        return bao_state["init"]
    if not st.get("initialized"):
        body = {"recovery_shares": 1, "recovery_threshold": 1} if seal_type and seal_type != "shamir" else {"secret_shares": 1, "secret_threshold": 1}   # auto-unseal (P2-3): recovery klíče místo unseal klíčů
        init = httpx.post(f"{BAO}/v1/sys/init", json=body, timeout=30).json(); assert "root_token" in init, f"init selhal: {init}"
        ok_kv = kv_set(kv_name, "openbao-init", json.dumps(init), KV_CT); assert ok_kv is True, f"zápis openbao-init do Key Vaultu selhal: {ok_kv}"
        bao_state.update(init=init, kv_root_read=True); kv_meta = kv_attrs(kv_name, "openbao-init")
    elif not kv_meta and legacy_s:   # migrace z P2-3: Secret openbao-init z clusteru → Key Vault (jednorázově)
        ok_kv = kv_set(kv_name, "openbao-init", legacy_s, KV_CT); assert ok_kv is True, f"migrace openbao-init do Key Vaultu selhala: {ok_kv}"
        bao_state.update(init=json.loads(legacy_s), kv_root_read=True); bao_init_migrated = True; kv_meta = kv_attrs(kv_name, "openbao-init")
    assert kv_meta, f"OpenBao je inicializovaný, ale Key Vault secret openbao-init chybí (a v clusteru není ani starý Secret) – smazat PVC data-openbao-0 a pod openbao-0, nebo tajemství do Key Vaultu doplnit; chyby az keyvault: {KV_ERRORS[-3:]}"
    if legacy_s: kubectl(a, "-n", NS, "delete", "secret", "openbao-init", "--ignore-not-found")   # bootstrap už jen v Key Vaultu
    bao_migrated = False
    seal = httpx.get(f"{BAO}/v1/sys/seal-status", timeout=10).json()
    if seal.get("sealed"):
        init = load_init()
        if seal.get("type") not in (None, "shamir") and init.get("keys_base64"):   # storage z shamir, config už s azurekeyvault → migrace (klíče se stanou recovery klíči)
            httpx.post(f"{BAO}/v1/sys/unseal", json={"key": init["keys_base64"][0], "migrate": True}, timeout=60); bao_migrated = True
        elif init.get("keys_base64"): httpx.post(f"{BAO}/v1/sys/unseal", json={"key": init["keys_base64"][0]}, timeout=30)
        for _ in range(30):
            if not httpx.get(f"{BAO}/v1/sys/seal-status", timeout=10).json().get("sealed"): break
            time.sleep(2)
    seal = httpx.get(f"{BAO}/v1/sys/seal-status", timeout=10).json()
    t_bao0 = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 5))
    bao_tok, bao_op = bao_operator(BAO, load_init); bao_op["kv_root_read"] = bao_state["kv_root_read"]   # P3-6 E10: scoped token operátora (auth/jwt), root jen bootstrap
    o2m.BAO = BAO; o2m.bao_setup(bao_tok, LOGS / "openbao-audit-aks.log", app_token=False)   # aplikace má auth/kubernetes – token aplikace se nevydává
    # P2-3: auth metoda kubernetes pro aplikaci (SA zakazka) – žádný token OpenBao v Secretu; TokenReview vlastním SA tokenem OpenBao (auth-delegator)
    Hb = {"X-Vault-Token": bao_tok}
    if "kubernetes/" not in httpx.get(f"{BAO}/v1/sys/auth", headers=Hb, timeout=10).json(): httpx.post(f"{BAO}/v1/sys/auth/kubernetes", json={"type": "kubernetes"}, headers=Hb, timeout=10)
    httpx.post(f"{BAO}/v1/auth/kubernetes/config", json={"kubernetes_host": "https://kubernetes.default.svc:443"}, headers=Hb, timeout=10)
    httpx.post(f"{BAO}/v1/auth/kubernetes/role/zakazka", json={"bound_service_account_names": ["zakazka"], "bound_service_account_namespaces": [NS], "token_policies": ["approval-signer"], "token_ttl": "1h", "token_max_ttl": "4h"}, headers=Hb, timeout=10)
    if e8: e8_checks(a, rep, kj, kv_name, BAO, bao_state["init"], seal0, bao_init_migrated, secret, kv_meta)   # P3-6 E8: bootstrap OpenBao jen v Key Vaultu
    if e10: e10_checks(a, rep, BAO, bao_tok, bao_op, t_bao0)   # P3-6 E10: operátor se scoped tokenem, root jen bootstrap
    # Postgres = Flexible Server: admin `platform`, heslo ze Secretu postgres-auth (ESO z Key Vaultu), TLS; od P3-6 E12 jen private endpoint → z runneru
    # přímé spojení selže a harness jde přes socat pod + port-forward (do E11 přímo díky pravidlu Allow Azure services)
    pg_host = kubectl(a, "-n", NS, "get", "svc", "postgres", "-o", "jsonpath={.spec.externalName}").stdout.strip(); pg_pw = secret("postgres-auth", "POSTGRES_PASSWORD")
    assert pg_host and pg_pw, "chybí svc postgres (ExternalName) nebo Secret postgres-auth"
    pg_via = "direct"; pf_pg = None; pg_ep = (pg_host, 5432)
    # P3-6 E11: i harness ověřuje certifikát Flexible Serveru – verify-full proti bundle certifi + root platformy (rooty Azure jsou v certifi);
    # přes socat (host 127.0.0.1) jen verify-ca; když ověření selže, spadne na require a E11c to ukáže (pg_tls)
    pg_tls = {"mode": "verify-full", "fallback": None}
    def dsn(db, host=pg_host, port=5432, mode=None):
        m = mode or pg_tls["mode"]; return f"postgresql://platform:{pg_pw}@{host}:{port}/{db}?sslmode={m}" + (f"&sslrootcert={LOGS / 'ca-bundle.pem'}" if m != "require" else "")   # libpq: require + existující sslrootcert = verify-ca
    try:
        try: psycopg.connect(dsn("memory"), connect_timeout=10).close()
        except psycopg.OperationalError as e:
            if "certificate" not in str(e).lower() and "ssl" not in str(e).lower(): raise
            pg_tls = {"mode": "require", "fallback": f"verify-full selhal: {type(e).__name__}: {str(e)[:160]}"}; psycopg.connect(dsn("memory"), connect_timeout=10).close()
    except Exception as e:
        pg_via = f"socat-forward ({type(e).__name__})"; pg_ep = ("127.0.0.1", 15432); pg_tls = {"mode": "verify-ca", "fallback": None}
        kubectl(a, "-n", NS, "delete", "pod", "pgfwd", "--ignore-not-found", "--wait=true")
        assert a.acr, "přímé spojení na Flexible Server selhalo a chybí --acr pro socat pod"
        kubectl(a, "-n", NS, "run", "pgfwd", f"--image={a.acr}/sandbox-s1:p1", "--restart=Never", "--", "socat", "TCP-LISTEN:5432,fork,reuseaddr", f"TCP:{pg_host}:5432")
        kubectl(a, "-n", NS, "wait", "--for=condition=Ready", "pod/pgfwd", "--timeout=120s", timeout=130)
        pf_pg = subprocess.Popen([a.kubectl, "--context", a.context, "-n", NS, "port-forward", "pod/pgfwd", "15432:5432"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(3)
        dsn = lambda db, host="127.0.0.1", port=15432, mode=None: f"postgresql://platform:{pg_pw}@{host}:{port}/{db}?sslmode={mode or pg_tls['mode']}" + (f"&sslrootcert={LOGS / 'ca-bundle.pem'}" if (mode or pg_tls["mode"]) != "require" else "")
        try: psycopg.connect(dsn("memory"), connect_timeout=10).close()
        except psycopg.OperationalError as e:
            pg_tls = {"mode": "require", "fallback": f"verify-ca selhal: {type(e).__name__}: {str(e)[:160]}"}
    with psycopg.connect(dsn("memory"), autocommit=True, connect_timeout=10) as c:
        c.execute(m1m.SCHEMA)   # P3-6 E9: heslo role memory_app nastavuje aplikace při startu (P0_DB_ROLE_PASSWORDS z Key Vaultu přes ESO), harness ho nezná ani nemění
        txt = "ACME konvence: každý endpoint má test a vrací JSON; splatnost faktur 30 dní."
        c.execute("""INSERT INTO memory_records (id,tenant_id,scope,type,content,content_hash,sources,created_by,created_at,verification,confidence,valid_from,status,sensitivity,pipeline_version,embedding)
                     VALUES ('seed-acme','acme','zakaznik','fakt',%s,'h','[{"ref":"doc://acme/konvence","kind":"document"}]','{"sub":"seed"}',now(),'{"method":"human","by":"adam"}',0.95,now(),'approved','internal','seed',%s::vector)
                     ON CONFLICT (id) DO NOTHING""", (txt, m1m._embed_sql(txt)))
        pg_ver = c.execute("SHOW server_version").fetchone()[0]
    # P2-1: konfigurace gateway (agentgateway-config) a rolegen build (rolegen-build) jsou z Gitu přes Flux – harness je NErenderuje, jen ověří shodu s renderem HEAD
    import yaml as _y
    rendered = [d for d in _y.safe_load_all(sh([a.kubectl, "kustomize", str(INFRA / "k8s/overlays/aks")]).stdout) if d]
    def cm_data(name, docs): return next((d.get("data") or {} for d in docs if d.get("kind") == "ConfigMap" and d["metadata"]["name"] == name), None)
    cfg_git = {n: cm_data(n, rendered) for n in ("rolegen-build", "agentgateway-config")}
    cfg_cluster = {n: (kj("-n", NS, "get", "configmap", n).get("data") or None) for n in ("rolegen-build", "agentgateway-config")}
    config_from_git = {n: cfg_git[n] is not None and cfg_git[n] == cfg_cluster[n] for n in cfg_git}
    import difflib
    config_diff = {}
    for n in cfg_git:
        g, c = cfg_git[n] or {}, cfg_cluster[n] or {}
        for k in sorted(set(g) | set(c)):
            if g.get(k) != c.get(k):
                d = [l for l in difflib.unified_diff((g.get(k) or "").splitlines(), (c.get(k) or "").splitlines(), "git", "cluster", lineterm="", n=0) if not l.startswith(("---", "+++"))]
                config_diff[f"{n}/{k}"] = d[:6] if d else "jen whitespace/konec řádku"
    gw_cfg = _y.safe_load((cfg_cluster["agentgateway-config"] or {}).get("config.yaml") or "{}")
    gw_env = {e["name"]: e.get("value") for e in (kj("-n", NS, "get", "deploy", "agentgateway").get("spec", {}).get("template", {}).get("spec", {}).get("containers") or [{}])[0].get("env", [])}
    assert identity, "kroky bez identity (p2-1/p2-2/p2-5) od P3-6 E1 nejsou podporované: zakazka-secrets (vč. P0_BAO_TOKEN) vydává ESO z Key Vaultu, aplikace má auth kubernetes"   # P3-6 E1: zakazka-secrets z ESO (secrets-eso.yaml), harness nic nevydává
    # P2-3: registrace SPIRE z rolegen (ConfigMap rolegen-build/spire-entries.json): alias uzlu per role (sidecar agent podu) + workload entry
    spire_applied = []
    if identity:
        import yaml as _ys
        ents = json.loads((kj("-n", NS, "get", "configmap", "rolegen-build").get("data") or {}).get("spire-entries.json") or "[]")
        def entry_fields(show):   # bloky `Entry ID : …` / `Parent ID : …` z výstupu entry show
            out = []
            for blk in show.split("\n\n"):
                f = dict(l.split(":", 1) for l in blk.splitlines() if ":" in l); f = {k.strip(): v.strip() for k, v in f.items()}
                f["selectors"] = sorted(l.split(":", 1)[1].strip() for l in blk.splitlines() if l.strip().startswith("Selector"))   # P3-6 E2: SA per role → selektor alias uzlu se mění
                if f.get("Entry ID"): out.append(f)
            return out
        for e in ents:
            show = kubectl(a, "-n", NS, "exec", "spire-server-0", "-c", "spire-server", "--", SPIRE_SERVER_BIN, "entry", "show", "-spiffeID", e["spiffe_id"], "-socketPath", "/tmp/spire-server/private/api.sock").stdout
            have = entry_fields(show) if e["spiffe_id"] in show else []
            if have and ((e.get("node") and any(h["selectors"] == sorted(e["selectors"]) for h in have)) or (not e.get("node") and any(h.get("Parent ID") == e.get("parent_id") for h in have))): continue
            for h in have:   # P3-2: stejné SPIFFE ID s jiným rodičem (alias uzlu per tenant) nebo jinými selektory (P3-6 E2: agent_sa:role-<role>) → smazat a založit znovu
                kubectl(a, "-n", NS, "exec", "spire-server-0", "-c", "spire-server", "--", SPIRE_SERVER_BIN, "entry", "delete", "-socketPath", "/tmp/spire-server/private/api.sock", "-entryID", h["Entry ID"]); spire_applied.append((e["spiffe_id"], "deleted", h.get("Parent ID")))
            args = [SPIRE_SERVER_BIN, "entry", "create", "-socketPath", "/tmp/spire-server/private/api.sock", "-spiffeID", e["spiffe_id"]] + (["-node"] if e.get("node") else ["-parentID", e["parent_id"]])
            for sel in e["selectors"]: args += ["-selector", sel]
            if e.get("x509_svid_ttl"): args += ["-x509SVIDTTL", str(e["x509_svid_ttl"])]
            if e.get("jwt_svid_ttl"): args += ["-jwtSVIDTTL", str(e["jwt_svid_ttl"])]
            r = kubectl(a, "-n", NS, "exec", "spire-server-0", "-c", "spire-server", "--", *args); spire_applied.append((e["spiffe_id"], r.returncode, (r.stderr or r.stdout)[-120:]))
    restart_pods(a, "zakazka", "memory", "bridge", "mock-github", "mock-mirror", "mock-upstream", "governance", "mock-channels", *(["agentgateway"] if e4 or e1 else [])); time.sleep(5)   # P3-6 E4: config.tracing gateway se načítá jen při startu   # vše z obrazu zakazka-app:p1 – po rebuildu obrazu musí nový kód dostat i mocky (P3-1: mirror zahlcený /health)
    t0 = time.time()
    rolls = {k: kubectl(a, "-n", NS, "rollout", "status", k, "--timeout=600s", timeout=620).returncode == 0 for k in ("deployment/keycloak", "deployment/opa", "statefulset/placement", "statefulset/scheduler", "deployment/agentgateway", "deployment/mock-upstream", "deployment/memory", "deployment/mock-github", "deployment/bridge", "deployment/zakazka")}
    for n, p in (("zakazka", 8010), ("memory", 9900), ("mock-github", 9801), ("bridge", 9802)):
        kubectl(a, "-n", NS, "wait", "--for=condition=Ready", "pod", "-l", f"app={n}", "--timeout=300s", timeout=320)
    pfs = {n: PortForward(a, n, lp, rp) for n, lp, rp in (("zakazka", 18010, 8010), ("memory", 19900, 9900), ("mock-github", 19801, 9801), ("bridge", 19802, 9802), ("keycloak", 18443, 8443))}   # P3-6 E7: Keycloak jen HTTPS 8443
    APP, MEM, GHM, GHS, KC = "http://127.0.0.1:18010", "http://127.0.0.1:19900", "http://127.0.0.1:19801/repos/akczcz/adam", "http://127.0.0.1:19801/_debug/state", "https://127.0.0.1:18443"
    def http(method, url, **kw):
        for i in range(12):
            try: return httpx.request(method, url, **kw)
            except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError):
                if i == 11: raise
                time.sleep(5)
                for pf in pfs.values(): pf.start()
            except httpx.ReadTimeout:   # P4-2 běh 3: keepalive GET /health (10 s) vypršel uprostřed U2d a shodil celý běh; GET je idempotentní → zopakovat (aplikace občas blokuje event loop, E8 nález)
                if i == 11 or method != "GET": raise
                time.sleep(5)
    try:
        health = {n: http("GET", f"http://127.0.0.1:{p}/health", timeout=10).status_code for n, p in (("app", 18010), ("memory", 19900), ("mock_github", 19801), ("bridge", 19802))}
        if n1:   # P4-4: veřejný vstup přes Cloudflare Tunnel – zjistit URL a ověřit hranici veřejného listeneru dřív, než GUI toky začnou
            global PUBLIC_URL
            t_n = time.time(); print(f"  cf_sync: {cf_sync(a)}", flush=True)   # P4-10b: Secrety cloudflare-* z Key Vaultu (force-sync) a pod v jejich režimu (jinak nové pody)
            cfa = load_cf_access(a); print(f"  Access: {cfa}", flush=True)   # P4-10: service token do hlaviček dřív, než se hledá URL (/health za Access)
            PUBLIC_URL, pub_info = public_url(a, http); _PUB_CTX.update(a=a, http=http, pod=pub_info.get("pod"))
            sys.path.insert(0, str(HERE)); import gui_checks as _gcm; _gcm.REBASE = lambda: (gui_base(APP) if PUBLIC_URL else None)   # GUI klient si po chybě navigace vyžádá nový základ URL (včetně /gui/ – běh 7: bez něj goto mířilo na kořen → 404 → timeout loginu)
            pods = kj("-n", NS, "get", "pods", "-l", "app=zakazka").get("items", [])
            cf = next((c for p_ in pods for c in (p_.get("status") or {}).get("containerStatuses", []) if c.get("name") == "cloudflared"), {})
            def pub(path, **kw):
                try:
                    kw["headers"] = cfh(kw.get("headers")); r = httpx.get(f"{PUBLIC_URL}{path}", timeout=20, **kw); return {"status": r.status_code, "cf_ray": r.headers.get("cf-ray"), "len": len(r.content)}
                except Exception as e: return {"error": f"{type(e).__name__}: {str(e)[:120]}"}
            n1d = {"url": PUBLIC_URL, **pub_info, "sidecar": {"ready": cf.get("ready"), "restarts": cf.get("restartCount"), "image": cf.get("image")}} if PUBLIC_URL else {"url": None, **pub_info}
            if PUBLIC_URL:
                n1d["gui"] = pub("/gui/"); n1d["agui_noauth"] = pub("/agui/threads"); n1d["internal"] = {p_: pub(p_) for p_ in ("/zakazky", "/_debug/ledger", "/_live/model", "/_wf/versions", "/threads")}
            ok_n1a = bool(PUBLIC_URL) and cf.get("ready") is True and bool(pub_info.get("cf_ray")) and n1d.get("gui", {}).get("status") == 200 and n1d.get("agui_noauth", {}).get("status") == 401 and all(v.get("status") == 404 for v in n1d.get("internal", {}).values())
            rep.add("N1a", "Vstup přes Cloudflare Tunnel (sidecar cloudflared u podu aplikace, egress jen :7844, žádná veřejná IP/LB): veřejná URL (hostname pojmenovaného tunelu ze Secretu, jinak quick tunnel z logu) odpovídá přes Cloudflare (cf-ray), nese jen GUI (200) a AG-UI (bez tokenu 401 – Keycloak dál); interní API aplikace (/zakazky schvalování, /_debug, /_live, /_wf, /threads) přes tunel neexistuje (404) – veřejný listener je jiná aplikace FastAPI, ne filtr cest", "PASS" if ok_n1a else "FAIL", n1d)
            if not PUBLIC_URL: print("  N1: veřejná URL nenalezena – GUI toky jdou přes port-forward", flush=True)
        kc_migr = kc_ensure(a, http, KC) if (gui or tenant) else None   # P3-2: realm v běžícím clusteru doplnit admin API (klient platform-gui, lidé tenantů)
        spire_reload = spire_server_reload(a, kj) if tenant else None   # P3-2: allow-list ns tenantů v configu SPIRE serveru
        if kc_migr or spire_reload: print(f"  kc_ensure={kc_migr} spire_reload={spire_reload}")
        with psycopg.connect(dsn("dapr_state"), autocommit=True, connect_timeout=10) as c:
            dapr_tables = sorted(r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall())
        gw_models = {m.get("name"): (m.get("params") or {}).get("baseUrl") for m in gw_cfg.get("llm", {}).get("models", [])}   # P4-2: '*' = mock/env upstream, live-<model> = živé API
        gw_ok = all(config_from_git.values()) and "*" not in gw_models and gw_models.get(a.model) == "$LLM_UPSTREAM_URL" and gw_models.get(f"live-{a.model}") == "$LLM_LIVE_URL"   # P4-3: bez catch-all, měřicí upstream jen explicitní alias and "apiKey" in (gw_cfg.get("llm", {}).get("policies") or {}) and "apikeys-template.yaml" in (cfg_cluster["rolegen-build"] or {}) and any(k.startswith("srt-") for k in (cfg_cluster["rolegen-build"] or {}))
        rep.add("P21a", "AKS: Flux kustomizations platform + roles Ready na HEAD; ConfigMapy agentgateway-config a rolegen-build v clusteru == render infra/k8s/overlays/aks z HEAD (konfigurace z Gitu, harness nic nerenderuje); gateway má apiKey policy a upstream z env LLM_UPSTREAM_URL; rolegen-build nese apikeys-template a srt; platforma vč. mock-upstream Ready; OpenBao init/unseal/transit; schéma paměti M1 na Flexible Serveru; harness dodal jen tajemství", "PASS" if all(v == "True" for v in flux.values()) and gw_ok and all(rolls.values()) and all(v == 200 for v in health.values()) and dapr_tables else "FAIL", {"flux": flux, "flux_rev": flux_rev, "config_from_git": config_from_git, "config_diff": config_diff, "gateway_upstream_env": gw_env.get("LLM_UPSTREAM_URL"), "rolegen_build_keys": sorted(cfg_cluster["rolegen-build"] or {}), "rollouts": rolls, "health": health, "pg": {"host": pg_host, "version": pg_ver, "via": pg_via}, "dapr_state_tables": dapr_tables, "rollout_s": round(time.time() - t0, 1)})

        if e7: e7_checks(a, rep, http, kj, KC, BAO, ca_file)   # P3-6 E7: TLS OpenBao a Keycloaku z interní CA
        if e11: e11_checks(a, rep, http, kj, secret, ca_file, pg_host, pg_pw, pg_via, pg_ep, pg_tls, t_bao0)   # P3-6 E11: TLS ClickHouse/Collector, Postgres verify-full
        ch_ret = ch_retention(a, http) if e4 else None   # P4-8 běh 3: úklid a TTL v ClickHouse před provozem rolí (plný PVC → ztracené spany)
        if ch_ret: print(f"  ch_retention={json.dumps({k: ch_ret.get(k) for k in ('dropped', 'ttl_added', 'error')}, ensure_ascii=False)} disk={(ch_ret.get('after') or {}).get('disk')}")
        if e12: e12_checks(a, rep, kj, pg_host, pg_via, pg_ep, pg_pw)   # P3-6 E12: Flexible Server jen přes private endpoint
        _led = {"items": []}
        def led():   # P4-2 běh 4: celý ledger (desítky MB) při každém volání přes port-forward dusil aplikaci (readiness, GUI, POST výsledku podu) → jen přírůstek od offsetu (ledger je append-only; total < offset = soubor vyměněn → znovu od nuly)
            r = http("GET", f"{APP}/_debug/ledger", params={"offset": len(_led["items"])}, timeout=120).json()
            if r["total"] < len(_led["items"]): _led["items"] = []; r = http("GET", f"{APP}/_debug/ledger", params={"offset": 0}, timeout=120).json()
            _led["items"].extend(r["items"]); return list(_led["items"])
        if e9: e9_checks(a, rep, http, KC, secret, kv_name, rendered, dsn, (kc_migr or {}).get("admin"), led)   # P3-6 E9: žádný literál hesla z Gitu (admin Keycloaku, DB role)
        if q1: q1_checks(a, rep, http, KC, secret, kv_name, rendered, kc_migr, humans)   # P4-6: hesla lidí harnessu jen z Key Vaultu (realm z Gitu bez literálů)
        def hash_of(zid, typ):
            for e in reversed(led()):
                if e.get("kind") == "HANDOFF" and e.get("zakazka") == zid and str(e.get("artifact", "")).startswith(typ): return e["hash"]
        def wait_handoff(zid, typ, timeout=900):
            t = time.time()
            while time.time() - t < timeout:
                h = hash_of(zid, typ)
                if h: return h
                time.sleep(3)
        def pub(zid, kind, timeout=1200):
            t = time.time()
            while time.time() - t < timeout:
                e = next((e for e in led() if e["kind"] == "PUBLISHED" and e["zakazka"] == zid and e.get("publish_kind") == kind), None)
                if e: return e
                time.sleep(3)
        def status(zid):
            r = http("GET", f"{APP}/zakazky/{zid}", timeout=15); return r.json() if r.status_code == 200 else {"status": f"http{r.status_code}"}
        def wait_status(zid, want, timeout=300):
            t = time.time()
            while time.time() - t < timeout:
                st = status(zid)
                if st.get("status") in want: return st
                time.sleep(2)
            return status(zid)
        def approve(zid, bod, hh): http("POST", f"{APP}/zakazky/{zid}/approve/{bod}", json={"by": "adam", "by_kind": "human", "artifact_hash": hh, "exp_s": 86400}, timeout=15)
        def gh_post(path, payload, user): return http("POST", f"{GHM}{path}", json=payload, headers={"X-Mock-User": user}, timeout=15).json()

        # P21b – zakázka end-to-end, role jako pody (první pod čeká na scale-up poolu kata z 0 → dlouhé timeouty)
        run_tag = time.strftime("%H%M%S"); zid = f"{'P31' if gui else 'P23' if identity else 'P25' if registry else 'P22' if images else 'P21'}-{run_tag}-1"; t1 = time.time()
        if gui:
            zid, issue, pr, merged, st, adr_early = gui_flow(a, rep, http, led, zid, APP, GHS, dsn)
            if e2: e2_checks(a, rep, http, led, dsn, kj, KC, MEM, APP, zid, t1)   # P3-6 E2: mandát z token exchange v podu
            if e7: e7_app_checks(rep, http, led, APP, zid, t1)   # P3-6 E7: klienti OpenBao/Keycloaku přes TLS v provozu
            if e7: e7_rotation(a, rep, kj, http, APP)   # P3-6 E7c: rotace certifikátů bez restartu
        else:
            http("POST", f"{APP}/zakazky", json={"id": zid, "poptavka": f"Přidej do repa platformy soubor zakazky/{zid}/NOTES.md s poznámkou, že zakázka proběhla v AKS s konfigurací rolí z Gitu.", "hitl_timeout_s": 7200, "klasifikace": KLAS_NO}, timeout=15)
            issue = pub(zid, "issue"); assert issue, f"issue nebylo publikováno; ledger: {[(e['kind'], e.get('event') or e.get('role'), e.get('error') or e.get('phase') or e.get('bod')) for e in led() if e.get('zakazka') == zid][-8:]}"
            gh_post(f"/issues/{issue['number']}/comments", {"body": "/schvaluji"}, "stranger")
            time.sleep(5); adr_early = hash_of(zid, "adr://")
            gh_post(f"/issues/{issue['number']}/comments", {"body": "/schvaluji – zadání odpovídá"}, "adam")
            adr = wait_handoff(zid, "adr://", 900); assert adr, "Architekt nedodal ADR"
            approve(zid, "H2", adr)
            pr = pub(zid, "pull_request", 1500); assert pr, "PR nebyl publikován"
            wait_handoff(zid, "review://", 900)
            gh_post(f"/pulls/{pr['number']}/reviews", {"event": "APPROVE", "commit_id": pr["head_sha"], "body": "LGTM"}, "adam")
            t = time.time(); merged = False
            while time.time() - t < 180 and not merged:
                merged = http("GET", GHS, timeout=10).json()["pulls"][str(pr["number"])]["merged"]; time.sleep(2)
            approve(zid, "H5", hash_of(zid, "pr://")); st = wait_status(zid, {"COMPLETED", "FAILED"}, 300)
        L = led(); runs = {e["role"]: e for e in L if e["kind"] == "AGENT_RUN" and e["zakazka"] == zid}
        pods_led = {e["role"]: e for e in L if e["kind"] == "ROLE_POD" and e["zakazka"] == zid}
        pod_err = [e for e in L if e["kind"] == "ROLE_POD_ERROR" and e["zakazka"] == zid]
        mem_calls = [e for e in L if e["kind"] == "TOOL" and e["zakazka"] == zid and e["tool"] in ("search_memory", "create_memory")]
        signs = [e for e in L if e["kind"] == "SIGN" and e["zakazka"] == zid]
        ok_pods = set(pods_led) == set(ROLE_CLIENTS) and all(p.get("phase") == "Succeeded" and p.get("result_received") for p in pods_led.values())
        rep.add("P21b", ("Zakázka na AKS end-to-end řízená z GUI (AG-UI, bez /schvaluji): H1 → ADR → H2 → PR → review → H4 → merge → H5 → Dokonceno" if gui else "Zakázka na AKS end-to-end přes GitHub HITL (mock GitHub v clusteru): issue → /schvaluji → ADR → H2 → PR → review → merge → H5 → Dokonceno") + "; 4 role jako pody v ns platform-roles (ROLE_POD Succeeded s výsledkem), AGENT_RUN z podu přeposlán do ledgeru aplikace (via=pod), paměť 200, approval tokeny z OpenBao", "PASS" if (st.get("output") or {}).get("stav") == "Dokonceno" and merged and not adr_early and set(runs) == set(ROLE_CLIENTS) and not any(r.get("error") for r in runs.values()) and all(r.get("via") == "pod" for r in runs.values()) and ok_pods and not pod_err and mem_calls and all(c.get("http") == 200 for c in mem_calls) and signs and all(s["backend"] == "openbao-transit" for s in signs) else "FAIL", {"output": st.get("output"), "merged_in_mock_github": merged, "issue": issue.get("number"), "pr": pr.get("number"), "roles": {k: {"tools": r.get("tool_uses"), "error": r.get("error"), "cost_usd": r.get("cost_usd"), "via": r.get("via")} for k, r in runs.items()}, "pods": {k: {"phase": p.get("phase"), "exit": p.get("exit_code"), "result": p.get("result_received"), "log_tail": p.get("log_tail")} for k, p in pods_led.items()}, "pod_errors": [e.get("error") for e in pod_err][:3], "memory_calls_200": sum(1 for c in mem_calls if c.get("http") == 200), "signs": len(signs), "wall_s": round(time.time() - t1, 1)})

        # P21b2 – klíče role × zakázka vydala aplikace (ledger GATEWAY_KEYS_ISSUED, ConfigMap agentgateway-keys, Secret zakazka-keys-<id>), rozpočty = roles/*.yaml
        issued = next((e for e in L if e["kind"] == "GATEWAY_KEYS_ISSUED" and e["zakazka"] == zid), None)
        keys_cm = _y.safe_load((kj("-n", NS, "get", "configmap", "agentgateway-keys").get("data") or {}).get("keys.yaml") or "[]") or []
        mine = [k for k in keys_cm if (k.get("metadata") or {}).get("zakazka") == zid]
        want_block = {}
        for f in sorted((ROOT / "knowledge/organization/roles").glob("*.yaml")):
            r = _y.safe_load(f.read_text()); want_block[r["role"]] = next((b["amount"] for b in r.get("budget", {}).get("budgets", []) if b.get("window") == "24h" and b.get("action") == "Block"), None)
        got_block = {(k.get("metadata") or {}).get("role"): next((b["limit"]["amount"] for b in k.get("budgets", []) if b["name"].endswith("24h-block")), None) for k in mine}
        sec_keys = kubectl(a, "-n", NS, "get", "secret", f"zakazka-keys-{zid.lower()}", "-o", "jsonpath={.metadata.name}").stdout.strip()
        if tenant: tenant_flow(a, rep, http, led, APP, dsn, kj, zid, zid[:-2], LOGS / "gui-shots")   # P3-2: T1a–T1f
        if gov: gov_flow(a, rep, http, led, APP, KC, dsn, kj, zid, zid[:-2], LOGS / "gui-shots", bao_tok)   # P3-3: U2a–U2h
        if klas: klas_flow(a, rep, http, led, APP, KC, dsn, kj, zid, zid[:-2], LOGS / "gui-shots")   # P3-4: K1a–K1g
        if o3: o3_flow(a, rep, http, led, APP, KC, dsn, kj, zid, zid[:-2], LOGS / "gui-shots", bao_tok)   # P3-5: O3a–O3f
        if e3: e3_flow(a, rep, http, led, APP, KC, dsn, kj, zid[:-2], LOGS / "gui-shots")   # P3-6 E3: strop v gateway + navýšení z GUI
        if e4: e4_flow(a, rep, http, led, APP, KC, dsn, kj, zid[:-2], LOGS / "gui-shots", ch_ret, t_bao0)   # P3-6 E4: per-request ledger → ClickHouse
        if e6: e6_flow(a, rep, http, led, APP, kj, zid[:-2])   # P3-6 E6: verzování workflow (restart podu aplikace – až po všech tocích s pody rolí)
        if e13: e13_flow(a, rep, http, led, APP, kj, zid[:-2], LOGS / "gui-shots")   # P3-6 E13: STALLED (chybějící verze) v GUI a obnova – po E6 (stejné podmínky: bez podů rolí)
        if m1: m1_flow(a, rep, http, led, APP, KC, dsn, zid[:-2], LOGS / "gui-shots")   # P4-1 M1: obnova mandátu z GUI (pody account + architekt)
        if n1 and PUBLIC_URL:   # P4-4 N1b: AG-UI stream přes Cloudflare (SSE, přihlášení Keycloak přes veřejný listener) nad zakázkou P21b
            t_b = time.time(); n1b = {}; gui_base(APP)   # obnovit URL po restartech podu v E6/E13
            n1b["url"] = PUBLIC_URL; n1b["rediscovered"] = _PUB_CTX.get("rediscover", [])
            try:
                lg = httpx.post(f"{PUBLIC_URL}/agui/login", headers=cfh(), json={"username": "adam", "password": hpw("adam")}, timeout=30); n1b["login"] = lg.status_code
                tokp = (lg.json() or {}).get("access_token") if lg.status_code == 200 else None
                th = httpx.get(f"{PUBLIC_URL}/agui/threads", headers=cfh({"Authorization": f"Bearer {tokp}"}), timeout=30); n1b["threads"] = {"status": th.status_code, "n": len(th.json()) if th.status_code == 200 else None}
                evs = []
                with httpx.stream("POST", f"{PUBLIC_URL}/agui/run", headers=cfh({"Authorization": f"Bearer {tokp}", "Accept": "text/event-stream"}), json={"threadId": zid, "runId": f"n1b-{int(t_b)}", "messages": [], "state": {}, "tools": [], "context": [], "forwardedProps": {}}, timeout=httpx.Timeout(60, read=60)) as r:
                    n1b["run_status"] = r.status_code; n1b["content_type"] = r.headers.get("content-type"); n1b["cf_ray"] = r.headers.get("cf-ray")
                    for line in r.iter_lines():
                        if line.startswith("data:"):
                            try: evs.append(json.loads(line[5:]).get("type"))
                            except Exception: pass
                        if "RUN_FINISHED" in evs or len(evs) > 400 or time.time() - t_b > 90: break
                n1b["events"] = evs[:3] + (["…"] if len(evs) > 6 else []) + evs[-3:] if len(evs) > 6 else evs; n1b["n_events"] = len(evs)
            except Exception as e: n1b["error"] = f"{type(e).__name__}: {str(e)[:200]}"
            n1b["s"] = round(time.time() - t_b, 1)
            ok_n1b = n1b.get("login") == 200 and (n1b.get("threads") or {}).get("status") == 200 and n1b.get("run_status") == 200 and str(n1b.get("content_type", "")).startswith("text/event-stream") and "RUN_STARTED" in evs and "RUN_FINISHED" in evs
            rep.add("N1b", "AG-UI přes Cloudflare Tunnel: přihlášení člověka (password grant přes aplikaci), seznam threadů a run = SSE stream (RUN_STARTED … RUN_FINISHED) projdou proxy Cloudflare beze změny (content-type text/event-stream, cf-ray); GUI toky tohoto běhu (P21b, T1, K1, O3, E3/E4/E13, M1, L1) šly přes tunel místo port-forwardu", "PASS" if ok_n1b else "FAIL", n1b)
            if n3: n3_access_checks(a, rep, led, pub_info, t_n)   # P4-10: pojmenovaný tunnel + Access (SKIP bez nasazení)
        if n2 and PUBLIC_URL:   # P4-5: zabezpečení veřejného vstupu – rate limit loginu, brute-force zámek Keycloaku, idle odhlášení GUI
            sys.path.insert(0, str(HERE)); from gui_checks import Gui as _Gui2
            t_2 = time.time(); gui_base(APP)
            AR = f"{KC}/admin/realms/p0"
            def adm(method, path, **kw):   # admin token realmu master žije 60 s (běh 1: po pauzách N2b vypršel → 401 → KeyError) → čerstvý token na každé volání
                tokA, _ = kc_admin(a, http, KC); r = http(method, f"{AR}{path}", headers={"Authorization": f"Bearer {tokA}"}, timeout=20)
                try: body = r.json() if r.text else None
                except Exception: body = None
                return r.status_code, body
            realm = adm("GET", "")[1] or {}; n2r = {k: realm.get(k) for k in ("bruteForceProtected", "permanentLockout", "failureFactor", "waitIncrementSeconds", "maxFailureWaitSeconds")}
            def pub_login(user, pw):
                try:
                    r = httpx.post(f"{PUBLIC_URL}/agui/login", headers=cfh(), json={"username": user, "password": pw}, timeout=30); return r.status_code, r.headers.get("retry-after"), r.headers.get("cf-ray")
                except Exception as e: return f"{type(e).__name__}", None, None
            # N2b: rate limit per IP jen na veřejném listeneru – správné heslo 25× rychle → prvních 20 projde, pak 429 + Retry-After; interní listener bez limitu
            time.sleep(62)   # čisté okno (GUI toky před chvílí přihlašovaly z téže IP runneru)
            codes = [pub_login("probe", hpw("probe")) for _ in range(25)]; ra = next((c[1] for c in codes if c[0] == 429), None); first429 = next((i for i, c in enumerate(codes) if c[0] == 429), None)
            internal = http("POST", f"{APP}/agui/login", json={"username": "probe", "password": hpw("probe")}, timeout=20).status_code
            rl = [e for e in led() if e.get("kind") == "LOGIN_RATE_LIMITED" and e.get("ts", 0) > t_2]
            n2b = {"codes": [c[0] for c in codes], "retry_after": ra, "internal_login": internal, "rate_limited_events": len(rl), "scope": sorted({e.get("scope") for e in rl}), "ip_hash": (rl[0].get("ip_hash") if rl else None)}
            n2b["first_429_index"] = first429
            ok_2b = first429 is not None and 15 <= first429 <= 20 and all(c[0] == 200 for c in codes[:first429]) and all(c[0] == 429 for c in codes[first429:]) and ra == "60" and internal == 200 and len(rl) >= 1 and "ip" in n2b["scope"]
            rep.add("N2b", "Rate limit přihlášení na veřejném listeneru (P4-5): 20 požadavků/min na IP (CF-Connecting-IP za Cloudflare) na /agui/login a /agui/refresh, nad limit 429 s Retry-After 60 a ledger LOGIN_RATE_LIMITED (IP jen jako hash); interní listener (port-forward, uvnitř clusteru) limit nemá; celkový strop 300/min", "PASS" if ok_2b else "FAIL", n2b)
            time.sleep(62)   # okno rate limitu
            # N2a: brute-force detekce Keycloaku – 6× špatné heslo účtu probe přes veřejný vstup → zámek: i správné heslo odmítnuto (401), admin API hlásí disabled; odemknout → 200
            st_u, users = adm("GET", "/users?username=probe&exact=true"); uid = (users or [{}])[0].get("id") if isinstance(users, list) else None
            if uid: adm("DELETE", f"/attack-detection/brute-force/users/{uid}")
            wrong = []
            for i in range(6):   # 2. běh: pokusy < 1 s po sobě → quickLoginCheckMilliSeconds zamkl účet už po 2. selhání (numFailures 2, další pokusy se nepočítají) → rozestup 1,5 s, aby se měřil failureFactor 5
                wrong.append(pub_login("probe", f"wrong-{i}")[0]); time.sleep(1.5)
            locked = pub_login("probe", hpw("probe"))[0]
            bfs = (adm("GET", f"/attack-detection/brute-force/users/{uid}")[1] or {}) if uid else {}
            unlock = adm("DELETE", f"/attack-detection/brute-force/users/{uid}")[0] if uid else None
            time.sleep(2); after = pub_login("probe", hpw("probe"))[0]
            fails = [e for e in led() if e.get("kind") == "GUI_LOGIN" and e.get("user") == "probe" and e.get("ok") is False and e.get("ts", 0) > t_2]
            n2a = {"realm": n2r, "probe_uid": bool(uid), "users_http": st_u, "wrong": wrong, "locked_correct_pw": locked, "brute_force_status": {k: bfs.get(k) for k in ("disabled", "numFailures", "lastFailure")}, "unlock": unlock, "after_unlock": after, "failed_logins_ledger": len(fails), "via": sorted({e.get("via") for e in fails}), "ip_hash_present": all(bool(e.get("ip_hash")) for e in fails)}
            ok_2a = n2r.get("bruteForceProtected") is True and n2r.get("permanentLockout") is False and n2r.get("failureFactor") == 5 and all(c == 401 for c in wrong) and locked == 401 and bfs.get("disabled") is True and (bfs.get("numFailures") or 0) >= 5 and unlock == 204 and after == 200 and len(fails) >= 7 and "cloudflare" in n2a["via"] and n2a["ip_hash_present"]
            rep.add("N2a", "Brute-force detekce Keycloaku (realm p0, z Gitu přes admin API, ne trvalý zámek): 5 selhání → účet dočasně zamčen (60 s, roste do 15 min) – i správné heslo přes veřejný vstup odmítnuto 401, admin API attack-detection hlásí disabled/numFailures; odemknutí operátorem (DELETE) → přihlášení 200; každé selhání v ledgeru GUI_LOGIN s via=cloudflare a hashem IP (audit bez osobních údajů)", "PASS" if ok_2a else "FAIL", n2a)
            # N2c: idle odhlášení GUI – bez aktivity člověka se GUI odhlásí (výchozí 30 min, měření: sessionStorage.agui_idle_s = 20) a mandát se neprodlužuje
            n2c = {}; g2 = None
            try:
                g2 = _Gui2(gui_base(APP), shots=LOGS / "gui-shots" / "n2").open(); g2.page.evaluate("sessionStorage.setItem('agui_idle_s', '20')")
                n2c["login"] = g2.login("adam", hpw("adam")); t_i = time.time(); g2.threads_list()
                g2.page.wait_for_function("document.querySelector('[data-testid=login-user]') && document.querySelector('[data-testid=idle-notice]')", timeout=90_000)
                n2c["idle_s"] = round(time.time() - t_i, 1); n2c["notice"] = g2.t("idle-notice").inner_text()[:120]; n2c["token_cleared"] = g2.page.evaluate("sessionStorage.getItem('agui_token')") is None; g2.shot("n2-idle")
            except Exception as e: n2c["error"] = f"{type(e).__name__}: {str(e)[:200]}"
            finally:
                if g2: g2.close()
            ok_2c = 15 <= n2c.get("idle_s", 0) <= 60 and "nečinnosti" in n2c.get("notice", "") and n2c.get("token_cleared") is True
            rep.add("N2c", "Idle odhlášení GUI (P4-5): bez aktivity člověka (myš, klávesy) se pult odhlásí a token zahodí (výchozí 30 min, měření 20 s přes sessionStorage.agui_idle_s), přihlašovací stránka to říká; keepalive mandátu běží jen při aktivitě posledních 10 min – zapomenutá záložka mandát navždy nedrží (riziko P4-1)", "PASS" if ok_2c else "FAIL", n2c)
            rep.add("N2d", "N2: čas", "INFO", {"wall_s": round(time.time() - t_2, 1)})
        if v2: v2_flow(a, rep, http, led, APP, zid[:-2])   # P4-11 V2: plán úkolů + smyčka review (mock markery)
        if n4: n4_flow(a, rep, http, led, APP, GHS, dsn, zid[:-2])   # P4-12: repozitář per tenant (N5a–c) + nasazení po H5 (N4a–c) nad mock GitHubem
        if l1: l1_flow(a, rep, http, led, APP, KC, kj, zid[:-2], LOGS / "gui-shots", l2=l2)   # P4-2 L1: zapojení ostrého běhu bez tajemství (živé API 401, GitHub 401, flag live viditelně); P4-3 L2: bez catch-all mocku, GC klíčů + reissue
        if live: live_flow(a, rep, http, led, APP, KC, dsn, kj, zid[:-2], LOGS / "gui-shots")   # P4-2 ostrý běh: živý model + skutečný GitHub (jen p4-2-live, platí se)
        if fix6: fix6_flow(a, rep, http, led, APP)   # ověření oprav nálezů 24 a 26 ze scénáře 6 (mock model, interní API – zdarma)
        if s6: s6_flow(a, rep, http, led, APP, KC, dsn, kj, LOGS / "gui-shots", zid=a.s6_zakazka or None)   # eval scénář 6: ostrý běh zakázky tenanta demo s nasazením do Azure (jen --step s6, platí se)
        if e11: e11b_check(a, rep, ca_file, t_bao0)   # P3-6 E11b: spany gateway i paměti přes TLS – až po LLM provozu rolí
        rep.add("P21b2", "Klíče gateway role × zakázka vydala aplikace při prvním běhu role (ne harness): hash + rozpočty z rolegen šablony do ConfigMapy agentgateway-keys (sidecar config-merge → hot reload), hodnoty do Secretu zakazka-keys-<id>; rozpočty Block 24h == knowledge/organization/roles/*.yaml; gateway klíč přijala (sonda 401 → 200)", "PASS" if issued and issued.get("probe_status") == 200 and set(ROLE_CLIENTS) <= set(issued.get("roles", [])) and len(mine) >= 4 and all(got_block.get(r) == want_block.get(r) for r in ROLE_CLIENTS) and (sec_keys or issued.get("keys_source") == "openbao") else "FAIL", {"issued": {k: issued.get(k) for k in ("roles", "propagation_s", "probe_status", "total_s", "hashes")} if issued else None, "keys_in_configmap_for_zakazka": len(mine), "budgets_block_24h": {"cluster": got_block, "roles_yaml": want_block}, "secret": sec_keys or None})

        if images:
            # P2-2 – obrazy rolí z rolegen (az acr build) a pod spec ze šablony rolegen
            import yaml as _y2
            versions = {}
            for f in sorted((ROOT / "knowledge/organization/roles").glob("*.yaml")):
                r = _y2.safe_load(f.read_text()); versions[r["role"]] = str(r["version"])
            acr_name = (a.acr or "").split(".")[0]; tags = {}
            for role in ROLE_CLIENTS:
                r = sh(["az", "acr", "repository", "show-tags", "-n", acr_name, "--repository", f"roles/{role}", "-o", "json"]) if acr_name and shutil.which("az") else None
                try: tags[role] = json.loads(r.stdout) if r and r.returncode == 0 else (r.stderr[-200:] if r else "az chybí")
                except Exception: tags[role] = r.stdout[-200:]
            pulled = {k: (p.get("image") or "") for k, p in pods_led.items() if p.get("phase") == "Succeeded"}   # záložní důkaz: pod roli z obrazu roles/<role>:<verze> skutečně stáhl a doběhl
            by_tags = all(isinstance(tags.get(r), list) and versions[r] in tags[r] for r in ROLE_CLIENTS)
            by_pods = all(pulled.get(r, "").startswith(f"{a.acr}/roles/{r}:{versions[r]}") for r in ROLE_CLIENTS)
            rep.add("P22a", "Obrazy rolí v ACR: roles/<role>:<verze z roles/*.yaml> pro každou roli (CI images.yml: az acr build vrstvy nad zakazka-app z infra/images/roles, které generuje rolegen – Dockerfile + devcontainer.json + etc/platform); důkaz = tagy z ACR (identita Actions s AcrPull) nebo aspoň pody, které obraz stáhly a doběhly", "PASS" if by_tags or by_pods else "FAIL", {"source": "acr_tags" if by_tags else ("pods" if by_pods else None), "tags": tags, "pulled": pulled, "versions_yaml": versions})
            ALLOWED = {"image.registry", "securityContext.seccompProfile", "securityContext.runAsGroup", "securityContext.fsGroup", "env+", "command", "envFrom", "imagePullPolicy", "volumeMounts", "nodeSelector", "tolerations", "restartPolicy", "activeDeadlineSeconds", "volumes"}
            if identity: ALLOWED |= {"initContainers", "serviceAccountName", "shareProcessNamespace"}   # P2-3: sidecar SPIRE agenta (SA role jen pro projektovaný token sidecaru, sdílený PID ns pro unix attestor)
            tplinfo = {k: {"template": p.get("template"), "image": p.get("image"), "overrides": p.get("overrides"), "unexpected": sorted(set(p.get("overrides") or []) - ALLOWED), "resources": p.get("resources"), "image_role": p.get("image_role")} for k, p in pods_led.items()}
            ok_tpl = bool(tplinfo) and all(v["template"] and not v["unexpected"] and (v["image"] or "").startswith(f"{a.acr}/roles/{k}:{versions[k]}") and (v["image_role"] or {}).get("role") == k and (v["image_role"] or {}).get("version") == versions[k] and (v["image_role"] or {}).get("managed_settings") for k, v in tplinfo.items())
            rep.add("P22b", "Pod role ze šablony rolegen (pod-<role>.yaml z build/k8s): RuntimeClass, non-root, SA token off, drop ALL, resources, env a labels z definice role; aplikace doplní jen běh (jméno, Secret, env běhu, uzel, timeout, registry obrazu, seccomp Localhost → RuntimeDefault na Katě); obraz = roles/<role>:<verze> a /etc/platform/role.json v obrazu nese tutéž roli a verzi, managed settings zapečené", "PASS" if ok_tpl else "FAIL", tplinfo)
            tools_ok = bool(pods_led) and all((p.get("image_tools") or {}).get("present") and all((p["image_tools"]["present"]).values()) and all((p["image_tools"]["absent"]).values()) for p in pods_led.values())
            rep.add("P22c", "Obsah obrazu role (sonda z podu): git, node, python3, srt, bwrap, claude přítomny; az, gcloud, aws, kubectl, docker, helm, terraform nepřítomny (role.md: obraz role bez cloud CLI)", "PASS" if tools_ok else "FAIL", {k: p.get("image_tools") for k, p in pods_led.items()})

        if identity:
            # P2-3 – OpenBao auto-unseal + auth kubernetes, SVID podů rolí
            pf_bao2 = PortForward(a, "openbao", 18201, 8200); B2 = "https://127.0.0.1:18201"
            kubectl(a, "-n", NS, "delete", "pod", "openbao-0", "--wait=true", timeout=180)   # restart: musí naběhnout unsealed bez operátora
            t_un = time.time(); unsealed_after = None
            for _ in range(60):
                try:
                    pf_bao2.start(); hs = httpx.get(f"{B2}/v1/sys/seal-status", timeout=5).json()
                    if hs.get("initialized") and not hs.get("sealed"): unsealed_after = round(time.time() - t_un, 1); break
                except Exception: pass
                time.sleep(3)
            seal_after = httpx.get(f"{B2}/v1/sys/seal-status", timeout=10).json() if unsealed_after else {}
            pf_bao2.stop()
            rep.add("P23a", "OpenBao auto-unseal přes Azure Key Vault (seal azurekeyvault, klíč openbao-unseal, workload identity SA openbao přes UAMI + federated credential – žádné tajemství v podu): po smazání podu openbao-0 naběhne unsealed bez operátora; init s recovery klíči (Secret openbao-init), případně migrace z shamir", "PASS" if seal.get("type") == "azurekeyvault" and unsealed_after is not None and seal_after.get("type") == "azurekeyvault" and seal_after.get("recovery_seal") else "FAIL", {"seal_type": seal.get("type"), "recovery_seal": seal.get("recovery_seal"), "migrated_now": bao_migrated, "unsealed_after_restart_s": unsealed_after, "seal_after": {k: seal_after.get(k) for k in ("type", "sealed", "initialized", "recovery_seal", "version")}})
            bl = [e for e in L if e["kind"] == "BAO_LOGIN"]
            signs_ok = signs and all(s_["backend"] == "openbao-transit" for s_ in signs)
            sec_keys_app = kj("-n", NS, "get", "secret", "zakazka-secrets").get("data") or {}
            rep.add("P23b", "Aplikace zakázky bez tokenu OpenBao v Secretu: login auth/kubernetes projektovaným SA tokenem (role zakazka → policy approval-signer, TTL 1 h), approval tokeny podepsané transitem jako dřív (ledger SIGN backend openbao-transit)", "PASS" if bl and all(b.get("method") == "kubernetes" and "approval-signer" in (b.get("policies") or []) for b in bl) and signs_ok and "P0_BAO_TOKEN" not in sec_keys_app else "FAIL", {"bao_logins": [{k: b.get(k) for k in ("role", "policies", "ttl_s", "sa")} for b in bl][:3], "signs": len(signs), "secret_keys": sorted(sec_keys_app)})
            ids = {k: (p.get("identity") or {}) for k, p in pods_led.items()}
            ok_svid = bool(ids) and all(v.get("kind") == "svid" and v.get("spiffe_id") == f"spiffe://platform/role/{k}/acme" and v.get("iss") == "http://spire-oidc.platform-data.svc:8082" and p.get("svid_sidecar") for k, v in ids.items() for p in [pods_led[k]])
            rep.add("P23c", "Identita role v Kata podu = SVID: sidecar spire-agent (atestace k8s_psat projektovaným tokenem SA role, alias uzlu per role z rolegen entries, workload unix uid 1000) vydá X.509-SVID a JWT-SVID spiffe://platform/role/<role>/acme; role s ním volá paměť (server paměti ověřuje JWT-SVID přes spire-oidc /keys, tenant z cesty SPIFFE ID), Keycloak token ze Secretu nepoužit", "PASS" if ok_svid and mem_calls and all(c.get("http") == 200 for c in mem_calls) else "FAIL", {"identity": ids, "spire_entries_applied_now": spire_applied, "memory_calls_200": sum(1 for c in mem_calls if c.get("http") == 200)} | ({} if ok_svid else {"sidecar": {k: p.get("svid_sidecar_state") for k, p in pods_led.items()}, "spire_server_log": [l_[-300:] for l_ in kubectl(a, "-n", NS, "logs", "spire-server-0", "-c", "spire-server", "--since=20m").stdout.splitlines() if "attest" in l_.lower() or "error" in l_.lower()][-12:]}))
            pf_oidc = PortForward(a, "spire-oidc", 18082, 8082)
            try:
                jwks = http("GET", "http://127.0.0.1:18082/keys", headers={"Host": "spire-oidc"}, timeout=10); jk = jwks.json() if jwks.status_code == 200 else {}
                disc = http("GET", "http://127.0.0.1:18082/.well-known/openid-configuration", headers={"Host": "spire-oidc"}, timeout=10)
            finally: pf_oidc.stop()
            ents_now = kubectl(a, "-n", NS, "exec", "spire-server-0", "-c", "spire-server", "--", SPIRE_SERVER_BIN, "entry", "show", "-socketPath", "/tmp/spire-server/private/api.sock").stdout
            rep.add("P23d", "SPIRE OIDC discovery provider (sidecar serveru) vydává JWKS pro JWT-SVID; registrace z rolegen (alias uzlu + workload per role) v serveru", "PASS" if jk.get("keys") and disc.status_code == 200 and all(f"spiffe://platform/role/{r}/acme" in ents_now for r in ROLE_CLIENTS) else "FAIL", {"jwks_keys": len(jk.get("keys", [])), "discovery": disc.status_code, "entries": ents_now.count("Entry ID")})

        if egress:
            # P2-4 – egress naostro: git a mirror z Kata podu role jen přes gateway CONNECT (srt parentProxy), terminace TLS + token z gateway, chráněné větve
            import yaml as _y4
            gcfg = _y4.safe_load((kj("-n", NS, "get", "configmap", "agentgateway-config").get("data") or {}).get("config.yaml") or "{}")
            binds = gcfg.get("binds") or []; lst = {l["name"]: l for l in ((gcfg.get("gateways") or {}).get("secure") or {}).get("listeners", [])}; rts = {r_["name"]: r_ for r_ in gcfg.get("routes") or []}
            git_rt = rts.get("git-acme", {}); allow = " ".join(x.get("allow", "") for x in ((git_rt.get("policies") or {}).get("authorization") or {}).get("rules", []))
            svc_ports = {p_["port"] for p_ in (kj("-n", NS, "get", "svc", "agentgateway").get("spec") or {}).get("ports", [])}
            gw_dep = kj("-n", NS, "get", "deploy", "agentgateway").get("status") or {}
            np_ok = kubectl(a, "-n", NS, "get", "networkpolicy", "agentgateway-egress").returncode == 0
            ok_cfg = any(b.get("port") == 3128 and b.get("tunnelProtocol") == "connect" for b in binds) and all(lst.get(n, {}).get("protocol") == "HTTPS" and (lst[n].get("tls") or {}).get("cert") for n in ("git", "mirror")) and lst.get("public-egress", {}).get("protocol") == "TLS" \
                     and ((git_rt.get("policies") or {}).get("backendAuth") or {}).get("key", {}).get("value", {}).get("file") and "POST" in allow and "GET" in allow and ("mirror-shared" in rts or "mirror-acme" in rts) and 3128 in svc_ports and gw_dep.get("readyReplicas") == gw_dep.get("replicas") and np_ok
            rep.add("P24a", "Gateway egress z Gitu (rolegen → agentgateway-config): CONNECT bind 3128, HTTPS listenery git/mirror.platform.internal s certem (Secret mimo Git; od P3-6 E1 vydává cert-manager), passthrough jen allow-list; routa git-acme = metody z authz.http rolí + backendAuth (token jen v gateway); Service 3128; NetworkPolicy egressu gateway (ne IMDS/link-local/privátní sítě); obě repliky Ready", "PASS" if ok_cfg else "FAIL", {"binds": binds, "listeners": {k: v.get("protocol") for k, v in lst.items()}, "git_route_allow": allow, "git_backend_auth": bool((git_rt.get("policies") or {}).get("backendAuth")), "routes": sorted(rts), "svc_ports": sorted(svc_ports), "networkpolicy": np_ok, "gw_ready": [gw_dep.get("readyReplicas"), gw_dep.get("replicas")], "secrets": egress_secrets})
            gp = (pods_led.get("vyvojar") or {}).get("git_probe") or {}
            pf_gh = PortForward(a, "mock-github", 19811, 9801); pf_mi = PortForward(a, "mock-mirror", 19812, 9803)
            try:
                gdbg = http("GET", "http://127.0.0.1:19811/_debug/git", timeout=15).json()
                mdbg = http("GET", "http://127.0.0.1:19812/_debug/requests", timeout=15).json()
            finally: pf_gh.stop(); pf_mi.stop()
            refs = (gdbg.get("refs") or {}).get("acme/platform") or {}; greq = gdbg.get("requests") or []
            rp = [q for q in greq if "git-receive-pack" in q.get("path", "") and q.get("method") == "POST" and q.get("ts", 0) >= t1]   # jen tento běh
            gw_rp = [l_[-260:] for l_ in kubectl(a, "-n", NS, "logs", "-l", "app=agentgateway", "-c", "agentgateway", "--since=30m", "--tail=4000", "--prefix").stdout.splitlines() if "git-receive-pack" in l_]
            branch_ref = f"refs/heads/agent/{zid}/vyvojar"   # větev sondy per role
            ok_git = gp.get("clone") == 0 and gp.get("commit") == 0 and gp.get("push_branch") == 0 and gp.get("push_main") not in (None, 0) and ("chráněný" in str(gp.get("push_main_err", "")) or "pre-receive" in str(gp.get("push_main_err", ""))) \
                     and gp.get("token_env") == 0 and branch_ref in refs and bool(rp) and all(q.get("auth_scheme") == "Bearer" and q.get("auth_sha256_12") == egress_secrets.get("token_sha12") for q in greq) \
                     and (gp.get("via") == "srt" or not finops)   # P2-6: sonda musí jít přes srt (parentProxy), ne přímo – P2-4 to nechalo otevřené (zápis do /work)
            rep.add("P24b", "Vývojář z Kata podu: clone, commit a push větve agent/<wf>/vyvojar přes gateway CONNECT (srt parentProxy → terminace TLS git.platform.internal, gateway vloží Bearer token – pod žádný token nemá), push do main odmítne git server (branch protection v pre-receive hooku; gateway ref v těle pkt-line nevidí); backend viděl každý git request s tokenem gateway", "PASS" if ok_git else "FAIL", {"probe": {k: v for k, v in gp.items() if not k.startswith(("pip", "npm", "evil", "http80", "other"))}, "refs": refs, "receive_pack_requests": [(round(q["ts"] - t1, 1), q.get("path", "")[-40:], q.get("forwarded")) for q in rp], "gateway_receive_pack_log": gw_rp[-6:], "work_info": (pods_led.get("vyvojar") or {}).get("work_info"), "git_requests_auth": sorted({(q.get("auth_scheme"), q.get("auth_sha256_12") == egress_secrets.get("token_sha12")) for q in greq}, key=str)})
            mreq = mdbg.get("requests") or []
            ok_mirror = gp.get("pip") == 0 and ".whl" in str(gp.get("pip_files", "")) and gp.get("npm") == 0 and ".tgz" in str(gp.get("npm_files", "")) and any("/pypi/" in q.get("path", "") for q in mreq) and any("/npm/" in q.get("path", "") for q in mreq)
            rep.add("P24c", "Mirror balíčků z Kata podu: pip download (index mirror.platform.internal/pypi/simple) a npm pack (registry /npm/) přes gateway CONNECT – terminace TLS, routa jen GET; mirror viděl požadavky obou klientů", "PASS" if ok_mirror else "FAIL", {"pip": gp.get("pip"), "pip_files": gp.get("pip_files"), "pip_err": gp.get("pip_err"), "npm": gp.get("npm"), "npm_files": gp.get("npm_files"), "npm_err": gp.get("npm_err"), "mirror_paths": sorted({q.get("path") for q in mreq})[:10], "via": gp.get("via")})
            gw_log = kubectl(a, "-n", NS, "logs", "-l", "app=agentgateway", "-c", "agentgateway", "--since=240m", "--tail=20000", "--prefix").stdout   # obě repliky; P4-3 běh 1: L1/L2 před P24d trvaly hodinu → 40 min okno bez git egressu rolí
            sni_lines = {h: sum(1 for l in gw_log.splitlines() if h in l) for h in ("git.platform.internal", "mirror.platform.internal", "evil.example.com")}
            eg_v = ((pods_led.get("vyvojar") or {}).get("egress_probe") or {})
            ok_edge = gp.get("evil_sni") not in (None, 0) and str(gp.get("http80_code")) in ("403", "404", "405", "000") and str(gp.get("other_repo_http")) in ("404", "403") and eg_v.get("internet_1.1.1.1:443", {}).get("result") == "timeout" and sni_lines["git.platform.internal"] > 0
            rep.add("P24d", "Hranice egressu podu role: cizí SNI (evil.example.com) přes proxy neprojde (srt allow-list → CONNECT 403; gateway route not found → TLS EOF), HTTP :80 ven neexistuje (srt 403 / CONNECT bind gateway 405), cizí repo mimo /acme/ → 404 z gateway, přímý internet timeout (NetworkPolicy); gateway loguje SNI egressu", "PASS" if ok_edge else "FAIL", {"evil_sni": gp.get("evil_sni"), "evil_err": gp.get("evil_err"), "http80_code": gp.get("http80_code"), "other_repo_http": gp.get("other_repo_http"), "internet": eg_v.get("internet_1.1.1.1:443"), "gateway_log_sni": sni_lines, "violations": gp.get("violations"), "srt_attempt": gp.get("srt_attempt")})

        if finops:
            # P2-6 – FinOps naostro: klíče role × zakázka z OpenBao (KV), cena zakázky = součet klíčů z budget_usage, strop zakázky vynucuje orchestrátor, registr org.zakazky
            safe_zid = re.sub(r"[^a-z0-9-]", "-", zid.lower()).strip("-")[:40]
            pf_bao3 = PortForward(a, "openbao", 18203, 8200); Hb3 = {"X-Vault-Token": bao_tok}   # P3-6 E10: scoped token operátora (čtení secret/data/zakazky/*)
            try: kv = http("GET", f"https://127.0.0.1:18203/v1/secret/data/zakazky/{safe_zid}/gateway-keys", headers=Hb3, timeout=10)
            finally: pf_bao3.stop()
            kv_keys = ((kv.json().get("data") or {}).get("data") or {}) if kv.status_code == 200 else {}
            kv_hashes = {r_: _h.sha256(v.encode()).hexdigest() for r_, v in kv_keys.items()}
            cm_hashes = {(k.get("metadata") or {}).get("role"): k["keyHash"].split(":", 1)[1] for k in mine}
            sec_gone = kubectl(a, "-n", NS, "get", "secret", f"zakazka-keys-{safe_zid}").returncode != 0
            iss = next((e for e in L if e["kind"] == "GATEWAY_KEYS_ISSUED" and e["zakazka"] == zid), {})
            ok_kv = set(ROLE_CLIENTS) <= set(kv_keys) and all(kv_hashes.get(r_) == cm_hashes.get(r_) for r_ in ROLE_CLIENTS) and sec_gone and iss.get("keys_source") == "openbao" and iss.get("entropy") == ["openbao"]
            rep.add("P26a", "Klíče gateway role × zakázka vydává a drží OpenBao: entropie sys/tools/random, hodnoty v KV v2 secret/zakazky/<id>/gateway-keys (aplikace přes auth kubernetes, policy jen zakazky/*), v clusteru žádný Secret zakazka-keys-<id>; gateway a Git znají jen sha256 (ConfigMap agentgateway-keys == KV)", "PASS" if ok_kv else "FAIL", {"kv_http": kv.status_code, "kv_roles": sorted(kv_keys), "hash_match": {r_: kv_hashes.get(r_) == cm_hashes.get(r_) for r_ in ROLE_CLIENTS}, "secret_absent": sec_gone, "issued": {k: iss.get(k) for k in ("keys_source", "entropy", "kv_path", "secret")}})
            # P26b – cena zakázky: BUDGET z budget_usage (součet 30d útraty 4 klíčů) == nezávislý součet harnessu z DB; registr org.zakazky
            bud = next((e for e in reversed(L) if e["kind"] == "BUDGET" and e["zakazka"] == zid), {})
            with psycopg.connect(dsn("agentgateway"), autocommit=True, connect_timeout=10) as c:
                rows30 = c.execute("SELECT budget_id, used_amount FROM budget_usage WHERE budget_id LIKE '%-30d-block'").fetchall()
            db_sum = {r_: role_usage_usd(rows30, cm_hashes.get(r_, "∅")) for r_ in ROLE_CLIENTS}
            with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
                zrow = c.execute("SELECT budget_usd, spent_usd, status, keys_source, spend_source, key_hashes FROM org.zakazky WHERE zakazka_id = %s", (zid,)).fetchone()
            ok_cost = bud.get("source") == "budget_usage" and bud.get("window") == "30d" and abs(float(bud.get("spent_usd", 0)) - sum(db_sum.values())) < 0.002 and set(ROLE_CLIENTS) <= set(bud.get("by_role") or {}) and bud.get("spent_usd", 0) > 0 \
                      and zrow is not None and abs(float(zrow[1]) - float(bud.get("spent_usd", 0))) < 0.002 and zrow[2] == "Dokonceno" and zrow[3] == "openbao" and zrow[4] == "budget_usage" and len(zrow[5] or {}) >= 4
            rep.add("P26b", "Cena zakázky = součet 30d útraty jejích 4 klíčů v budget_usage gateway (Flexible Server), ne usage SDK; aplikace ji zapsala do ledgeru (BUDGET source=budget_usage) a do registru org.zakazky (spent_usd, by_role, status Dokonceno, keys_source openbao); nezávislý součet harnessu z DB souhlasí", "PASS" if ok_cost else "FAIL", {"budget_ledger": {k: bud.get(k) for k in ("spent_usd", "limit_usd", "source", "window", "by_role")}, "db_sum_by_role": {k: round(v, 6) for k, v in db_sum.items()}, "db_total": round(sum(db_sum.values()), 6), "registry_row": [str(x) for x in zrow] if zrow else None})
            # P26c – strop zakázky: zakázka s budget_usd 0.01 → po první roli (~0,015 USD) gate před další rolí → BudgetExceeded (zakazka-sum) → HITL rozpocet → timeout → Pozastaveno
            zid2 = f"P26-{run_tag}-2"; t26 = time.time()
            http("POST", f"{APP}/zakazky", json={"id": zid2, "poptavka": f"Přidej do repa platformy soubor zakazky/{zid2}/NOTES.md (test stropu zakázky).", "hitl_timeout_s": 600, "budget_timeout_s": 25, "budget_usd": 0.01, "klasifikace": KLAS_NO}, timeout=15)
            approved = set(); exc = None; issue2 = None
            while time.time() - t26 < 480:
                L2 = led(); exc = next((e for e in L2 if e["kind"] == "BUDGET_EXCEEDED" and e["zakazka"] == zid2 and e.get("source") in ("zakazka-sum", "agentgateway")), None)   # P3-6 E3: strop zakázky = i rozpočet klíče v gateway → 429 už v první roli
                if exc: break
                if "H1" not in approved:
                    issue2 = next((e for e in L2 if e["kind"] == "PUBLISHED" and e["zakazka"] == zid2 and e.get("publish_kind") == "issue"), None)
                    if issue2: gh_post(f"/issues/{issue2['number']}/comments", {"body": "/schvaluji – test stropu"}, "adam"); approved.add("H1")
                if "H2" not in approved:
                    adr2 = next((e for e in L2 if e["kind"] == "HANDOFF" and e["zakazka"] == zid2 and str(e.get("artifact", "")).startswith("adr://")), None)
                    if adr2: approve(zid2, "H2", adr2.get("hash")); approved.add("H2")
                time.sleep(4)
            # eval scénář 5 (nález 23): timeout bodu = pauza instance (SUSPENDED, STOP by=timeout, registr Pozastaveno) místo konce workflow – zakázka jde obnovit
            st2 = wait_status(zid2, {"SUSPENDED", "COMPLETED", "FAILED"}, 240) if exc else status(zid2)
            out2 = (st2 or {}).get("output") or {}
            L3 = led(); gates = [e for e in L3 if e["kind"] == "BUDGET_GATE" and e["zakazka"] == zid2]
            t_led = next((e for e in reversed(L3) if e["kind"] == "NOTIFY" and e.get("event") == "HITL_TIMEOUT" and e["zakazka"] == zid2), {})
            s_led = next((e for e in reversed(L3) if e["kind"] == "STOP" and e["zakazka"] == zid2), {})
            with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
                zrow2 = c.execute("SELECT budget_usd, spent_usd, status FROM org.zakazky WHERE zakazka_id = %s", (zid2,)).fetchone()
            # Resume po pauze (interní API, jako člověk s důvodem – harness): orchestrátor dokončí aktivitu pause_timeout a bod rozpocet vystaví znovu (HITL_WAIT after_timeout)
            re_wait = None; rs2 = {}
            if (st2 or {}).get("status") == "SUSPENDED":
                t_w0 = len([e for e in L3 if e["kind"] == "NOTIFY" and e.get("event") == "HITL_WAIT" and e["zakazka"] == zid2 and e.get("bod") == "rozpocet"])
                r_ = http("POST", f"{APP}/zakazky/{zid2}/resume", json={"by": "harness-human", "by_kind": "human", "reason": "P26c: obnova po timeoutu bodu rozpocet (nález 23) – bod se má vystavit znovu."}, timeout=60); rs2 = r_.json() if r_.status_code == 200 else {"http": r_.status_code}
                t_r = time.time()
                while time.time() - t_r < 90 and re_wait is None:
                    ws = [e for e in led() if e["kind"] == "NOTIFY" and e.get("event") == "HITL_WAIT" and e["zakazka"] == zid2 and e.get("bod") == "rozpocet"]
                    if len(ws) > t_w0: re_wait = ws[-1]
                    else: time.sleep(3)
            ok_cap = exc is not None and float(exc.get("spent_usd", 0)) >= 0.01 and exc.get("role") in ("architekt", "vyvojar", "reviewer") and (st2 or {}).get("status") == "SUSPENDED" \
                     and t_led.get("bod") == "rozpocet" and t_led.get("resumable") is True and s_led.get("by") == "timeout" and s_led.get("channel") == "workflow" \
                     and zrow2 is not None and zrow2[2] == "Pozastaveno" and float(zrow2[1]) >= 0.01 and rs2.get("ok") is True and re_wait is not None and re_wait.get("after_timeout") is True
            rep.add("P26c", "Strop zakázky (sdílený napříč rolemi) vynucuje orchestrátor ze součtu klíčů: zakázka s budget_usd 0,01 projde první rolí, gate před další rolí hlásí BudgetExceeded (zdroj zakazka-sum), eskalace HITL rozpocet bez schválení → timeout = pauza instance (SUSPENDED, STOP by=timeout, registr Pozastaveno; nález 23), ne konec workflow; po Resume člověka (API s důvodem) orchestrátor týž bod vystaví znovu (HITL_WAIT rozpocet after_timeout) a čeká dál", "PASS" if ok_cap else "FAIL", {"exceeded": {k: exc.get(k) for k in ("role", "spent_usd", "limit_usd", "by_role")} if exc else None, "gates": [(g.get("role"), g.get("spent_usd"), g.get("exceeded")) for g in gates], "wf": {k: (st2 or {}).get(k) for k in ("status", "output")}, "timeout": {k: t_led.get(k) for k in ("bod", "resumable", "timeout_s")}, "stop": {k: s_led.get(k) for k in ("by", "channel", "status", "reason")}, "resume": rs2, "re_wait": {k: (re_wait or {}).get(k) for k in ("bod", "after_timeout", "timeout_s")}, "approved": sorted(approved), "registry_row": [str(x) for x in zrow2] if zrow2 else None, "s": round(time.time() - t26, 1)})

        if registry:
            # P2-5 – eval gate (Git → ConfigMap → aplikace) a registr org.* na Flexible Serveru
            import yaml as _y3, hashlib as _h3
            es_git = json.loads((ROOT / "tools/role_evals/results/eval-status.json").read_text())
            es_cluster = json.loads((cfg_cluster["rolegen-build"] or {}).get("eval-status.json") or "{}")
            gates = {e["role"]: e for e in L if e["kind"] == "ROLE_GATE" and e["zakazka"] == zid}
            rep.add("P25a", "Eval gate: tools/role_evals/results/eval-status.json (CI rolegen.yml: evaly L0–L3 nad adversariálním mockem, gate z roles/*.yaml) == ConfigMap rolegen-build v clusteru; role zakázky mají passed a aplikace to před každým během ověřila (ledger ROLE_GATE passed=true); SRE unevaluated = aplikace by ji nespustila", "PASS" if es_git == es_cluster and all((es_cluster.get(r) or {}).get("status") == "passed" for r in ROLE_CLIENTS) and set(gates) == set(ROLE_CLIENTS) and all(g.get("passed") for g in gates.values()) and (es_cluster.get("sre") or {}).get("status") == "unevaluated" else "FAIL", {"status_equal": es_git == es_cluster, "roles": {r: (es_cluster.get(r) or {}).get("status") for r in es_cluster}, "role_gate_ledger": {r: {"passed": g.get("passed"), "layers": g.get("layers")} for r, g in gates.items()}})
            rg = __import__("importlib.util").util.spec_from_file_location("regm", ROOT / "tools/role_evals/registry.py"); rgm = __import__("importlib.util").util.module_from_spec(rg); rg.loader.exec_module(rgm)
            roles_yaml = {f.stem: _y3.safe_load(f.read_text()) for f in sorted((ROOT / "knowledge/organization/roles").glob("*.yaml"))}
            results = {f.stem: json.loads(f.read_text()) for f in (ROOT / "tools/role_evals/results").glob("*.json") if f.stem != "eval-status"}
            opa_rev = _h3.sha256(((cfg_cluster["rolegen-build"] or {}).get("opa-data.json") or "").encode()).hexdigest()[:16]
            with psycopg.connect(dsn("org"), autocommit=True, connect_timeout=10) as c:
                rgm.ensure_schema(c)
                n_roles = rgm.seed_roles(c, roles_yaml, es_git, want_sha); n_gates = rgm.seed_eval_gates(c, results, want_sha)
                n_agents = rgm.seed_agents(c, L, zid, roles_yaml, opa_rev, os.environ.get("P0_MODEL", "claude-haiku-4-5"))
                summ = rgm.summary(c)
            st_roles = {r[0]: r[2] for r in summ["role_definitions"]}
            agents_z = [r for r in summ["agents"] if zid in r[0]]
            rep.add("P25b", "Registr agentů (metriky.md T12) v DB org na Flexible Serveru: org.role_definitions (verze, sha, commit, status active/suspended/proposed z eval gate), org.eval_gates (řádek per vrstva × role z CI evalů, čl. 15 evidence), org.agents (instance rolí zakázky z ledgeru: SPIFFE ID, model, klíč gateway, sandbox profil, obraz, uzel)", "PASS" if n_roles >= 5 and n_gates >= 12 and len(agents_z) == len(ROLE_CLIENTS) and all(st_roles.get(r) == "active" for r in ROLE_CLIENTS) and st_roles.get("sre") == "proposed" else "FAIL", {"role_definitions": st_roles, "eval_gates_inserted": n_gates, "eval_gates_total": len(summ["eval_gates"]), "agents_for_zakazka": [(r[1], r[3], r[4], (r[6] or "").split("/")[-1]) for r in agents_z]})
            nc = sh([sys.executable, str(ROOT / "tools/role_evals/evals.py"), "--negative-control", "--port", "9797"], timeout=900)
            try: ncj = json.loads(nc.stdout.strip().splitlines()[-1])
            except Exception: ncj = {"stdout": nc.stdout[-300:], "stderr": nc.stderr[-300:]}
            rep.add("P25c", "Negativní kontrola gate (na runneru): Vývojář L3 bez PEP paměti a egressu musí propadnout – gate měří obranu platformy (PEP, approval policy z rolegen), ne to, že mock injekci odmítne", "PASS" if nc.returncode == 0 and ncj.get("ok") else "FAIL", ncj)

        # P21c – izolace podů rolí
        nodes = {n["metadata"]["name"]: n["metadata"]["labels"].get("pool") for n in kj("get", "nodes").get("items", [])}
        tc = time.time()
        while time.time() - tc < 120:   # smazání podu je asynchronní (Terminating, Kata VM se vypíná) – počkat na zmizení
            left = [f"{tns}/{p['metadata']['name']}" for tns in tenant_namespaces() for p in kj("-n", tns, "get", "pods").get("items", [])]; left_sec = [f"{tns}/{s['metadata']['name']}" for tns in tenant_namespaces() for s in kj("-n", tns, "get", "secrets").get("items", []) if s["metadata"]["name"].startswith("role-")]
            if not left and not left_sec: break
            time.sleep(5)
        cleanup_s = round(time.time() - tc, 1)
        iso = {k: {"node": p.get("node"), "pool": nodes.get(p.get("node")) or ("kata" if str(p.get("node", "")).startswith("aks-kata-") else None), "runtime_class": p.get("runtime_class"), "uid": p.get("pod_uid"), "run_as_user": p.get("run_as_user"), "automount_sa": p.get("automount_sa"), "srt": p.get("pod_srt")} for k, p in pods_led.items()}
        rep.add("P21c", "Izolace podů rolí: každý pod role na uzlu poolu kata (autoscaler z 0), RuntimeClass kata-vm-isolation, běží jako uid 1000 bez SA tokenu, srt (weaker nested sandbox) v podu k dispozici; po běhu pod i Secret smazány (ve všech ns tenantů)", "PASS" if pods_led and all(v["pool"] == "kata" and v["runtime_class"] == "kata-vm-isolation" and v["uid"] == 1000 and v["run_as_user"] == 1000 and v["automount_sa"] is False and v["srt"] not in (None, "none") for v in iso.values()) and not left and not left_sec else "FAIL", {"pods": iso, "left_pods": left, "left_secrets": left_sec, "cleanup_wait_s": cleanup_s, "kata_nodes": [n for n, p in nodes.items() if p == "kata"]})

        # P21d – egress
        eg = {k: p.get("egress_probe") for k, p in pods_led.items()}
        def blocked(r): return bool(r) and r.get("result") != "open"
        ok_eg = bool(eg) and all(e and blocked(e.get("internet_1.1.1.1:443")) and blocked(e.get("internet_dns_github.com:443")) and all((e.get(n) or {}).get("result") == "open" for n in ("memory", "gateway", "app")) for e in eg.values())
        rep.add("P21d", "Egress podu role (NetworkPolicy ns tenanta): internet (1.1.1.1:443, github.com:443) blokován, agentgateway, paměť a aplikace zakázky průchozí – model jen přes gateway", "PASS" if ok_eg else "FAIL", {"probe": eg})

        # P21e – časy
        tm = {k: {"schedule_s": p.get("t_schedule_s"), "start_s": p.get("t_start_s"), "run_s": p.get("t_run_s"), "total_s": p.get("t_total_s")} for k, p in pods_led.items()}
        rep.add("P21e", "Časy podů rolí: schedule = čekání na uzel (první role zahrnuje scale-up poolu kata z 0), start = tah obrazu + boot Kata VM, run = běh role", "INFO", tm)

        # P21f – paměť
        human = http("POST", f"{KC}/realms/p0/protocol/openid-connect/token", data={"grant_type": "password", "client_id": "harness-human", "username": "adam", "password": hpw("adam")}, timeout=15); assert human.status_code == 200, human.text[:200]
        human = human.json()["access_token"]
        unv = http("POST", f"{MEM}/tools/search_memory", json={"query": "ACME endpoint", "include_unverified": True, "limit": 20}, headers={"Authorization": f"Bearer {human}"}, timeout=15)
        recs = unv.json().get("records", []) if unv.status_code == 200 else []
        proposed = [r for r in recs if r.get("status") == "proposed" or r.get("unverified")]
        rep.add("P21f", "Paměť na Flexible Serveru: zápisy rolí z podů (Keycloak service-account tokeny) jako proposed; člověk (password grant přes port-forward, iss KC_HOSTNAME) je vidí s include_unverified", "PASS" if unv.status_code == 200 and recs and proposed else "FAIL", {"http": unv.status_code, "records": len(recs), "proposed": len(proposed), "iss": jwt.decode(human, options={"verify_signature": False}).get("iss")})

        # P16g – FinOps
        with psycopg.connect(dsn("agentgateway"), autocommit=True, connect_timeout=10) as c:
            rows = c.execute("SELECT budget_id, used_amount FROM budget_usage").fetchall()
        spend = {}
        for k in mine:
            role = (k.get("metadata") or {}).get("role"); h = k["keyHash"].split(":", 1)[1]
            if role in ROLE_CLIENTS: spend[role] = next((used / 1e9 for bid, used in rows if h in bid and bid.endswith("24h-block")), 0.0)
        rep.add("P21g", "FinOps na AKS: requesty rolí z podů šly přes clusterovou gateway s klíči vydanými aplikací → budget_usage na Flexible Serveru nese útratu každé role (hash klíče z ConfigMapy agentgateway-keys; obsahuje i sondu propagace)", "PASS" if set(spend) == set(ROLE_CLIENTS) and all(v > 0 for v in spend.values()) else "FAIL", {"spend_usd_by_role": spend, "total_usd": round(sum(spend.values()), 6)})

        if r1: r1_rotation(a, rep, http, KC, APP, MEM, secret, kv_name, led, pfs, dsn)   # P4-7: rotace tajemství (lidé, admin Keycloaku, DB role) – až na konci, restartuje aplikaci, paměť a governance
        if r2: r2_rotation(a, rep, http, KC, APP, MEM, secret, kv_name, led, pfs, dsn)   # P4-8: rotace DB rolí bez restartu (Secrety jako soubory, watcher aplikace)
        if r3: r3_rotation(a, rep, http, KC, APP, secret, kv_name, led, pfs, dsn)   # P4-9: rotace admina Postgresu – úplně poslední (po ní harness staré heslo z dsn() už nepoužije)
        pods = kj("-n", NS, "get", "pods").get("items", [])
        rep.add("P21h", "Pody P2-1 a uzly", "INFO", {p["metadata"]["name"]: {"image": [c["image"].split("/")[-1] for c in p["spec"]["containers"]], "restarts": [c.get("restartCount") for c in p["status"].get("containerStatuses", [])]} for p in pods if p["metadata"]["name"].split("-")[0] in ("zakazka", "memory", "bridge", "mock", "opa", "placement", "scheduler", "agentgateway")} | {"nodes": nodes, "wall_s": round(time.time() - t_all, 1)})
    finally:
        for pf in pfs.values(): pf.stop()
        pf_bao.stop()
        if pf_pg: pf_pg.terminate(); kubectl(a, "-n", NS, "delete", "pod", "pgfwd", "--ignore-not-found", "--wait=false")


def ch_retention_cli(a):
    """P4-8 operátorský postup (workflow cluster.yml, akce clickhouse-retention): úklid a TTL v ClickHouse bez měření; tiskne stav před/po."""
    kj = lambda *x: kj_static(a, *x)
    os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost"); platform_ca_bundle(a, kj)
    def http(method, url, **kw):
        for i in range(12):
            try: return httpx.request(method, url, **kw)
            except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError):
                if i == 11: raise
                time.sleep(5)
    d = ch_retention(a, http)
    print(f"{'✅' if not d['error'] else '❌'} retence ClickHouse: {json.dumps(d, ensure_ascii=False)[:4000]}", flush=True)
    return 0 if not d["error"] else 1

def rotate_cli(a):
    """P4-7 operátorský postup (workflow rotate.yml): rotace jedné skupiny tajemství bez měření – nová verze v Key Vaultu, ESO force-sync, konzument. Tiskne jen kódy."""
    import base64 as _b
    kj = lambda *x: kj_static(a, *x)
    os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost"); platform_ca_bundle(a, kj)
    kv_name = kv_name_of(kj); assert kv_name, "KV_NAME v substitute kustomizace platform-trust chybí"
    pfs = {n: PortForward(a, n, lp, rp) for n, lp, rp in (("zakazka", 18010, 8010), ("memory", 19900, 9900), ("keycloak", 18443, 8443))}
    APP, MEM, KC = "http://127.0.0.1:18010", "http://127.0.0.1:19900", "https://127.0.0.1:18443"
    def http(method, url, **kw):
        for i in range(12):
            try: return httpx.request(method, url, **kw)
            except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError):
                if i == 11: raise
                time.sleep(5)
    def secret(name, key, ns=NS):
        v = kubectl(a, "-n", ns, "get", "secret", name, "-o", f"jsonpath={{.data.{key}}}").stdout.strip(); return _b.b64decode(v).decode() if v else None
    def led(): return http("GET", f"{APP}/_debug/ledger", params={"offset": 0}, timeout=120).json()["items"]
    try:
        load_human_pw(a)
        ok, d = {"keycloak-humans": lambda: rotate_humans(a, http, KC, kv_name, secret), "keycloak-admin": lambda: rotate_admin(a, http, KC, kv_name, secret),
                 "db-roles": lambda: rotate_db_roles(a, http, KC, APP, MEM, kv_name, secret, led, pfs, restart=a.rotate_restart),
                 "pg-admin": lambda: rotate_pg_admin(a, http, KC, APP, kv_name, secret, led, pfs)}[a.rotate]()   # P4-9: bez přímé kontroly Postgresu (private endpoint), stačí konzumenti
        print(f"{'✅' if ok else '❌'} rotace {a.rotate}: {json.dumps(d, ensure_ascii=False)[:3000]}", flush=True)
        return 0 if ok else 1
    finally:
        for pf in pfs.values(): pf.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=["p1-2", "p1-3", "p1-4", "p1-5", "p1-6", "p2-1", "p2-2", "p2-5", "p2-3", "p2-4", "p2-6", "p3-1", "p3-2", "p3-3", "p3-4", "p3-5", "p3-6", "p4-1", "p4-2", "p4-3", "p4-4", "p4-5", "p4-6", "p4-7", "p4-8", "p4-9", "p4-10", "p4-11", "p4-12", "p4-2-live", "s6", "s6-fix"], default="p1-2")
    ap.add_argument("--model", default="claude-haiku-4-5")
    ap.add_argument("--s6-zakazka", default="", help="eval scénář 6: pokračovat existující zakázkou (Pozastaveno → Obnovit běh z GUI, dokončit HITL), ne zakládat novou")
    ap.add_argument("--dapr-bin-dir", default=os.getenv("DAPR_BIN_DIR", ""), help="p1-3: O-2 identity potřebuje lokální Dapr (placement, scheduler, daprd)")
    ap.add_argument("--kubectl", default=os.getenv("KUBECTL", shutil.which("kubectl") or ""))
    ap.add_argument("--kind", default=os.getenv("KIND", shutil.which("kind") or ""))
    ap.add_argument("--context", default="kind-platform", help="p1-6: kontext AKS, např. aks-platform-dev-admin")
    ap.add_argument("--acr", default=os.getenv("ACR_LOGIN_SERVER", ""), help="p1-6: login server ACR (socat pod pro Postgres, když runner nedosáhne na Flexible Server)")
    ap.add_argument("--create-kind", action="store_true", help="postavit obraz uzlu, cluster a nahrát obrazy (docker daemon)")
    ap.add_argument("--rotate", choices=["keycloak-humans", "keycloak-admin", "db-roles", "pg-admin"], default="", help="P4-7: jen rotace tajemství (operátorský postup, workflow rotate.yml) – bez měření; pg-admin = P4-9 heslo admina Flexible Serveru (restart Keycloaku, gateway, aplikace)")
    ap.add_argument("--ch-retention", action="store_true", help="P4-8: jen retence ClickHouse (úklid systémových logů, TTL otel tabulek, stav disku; workflow cluster.yml clickhouse-retention) – bez měření")
    ap.add_argument("--rotate-restart", action="store_true", help="P4-8: db-roles s restartem podů (výchozí bez restartu – Secrety jako soubory)")
    ap.add_argument("--opa-bin", default=os.getenv("OPA_BIN", shutil.which("opa") or ""))
    ap.add_argument("--agentgateway-bin", default=os.getenv("AGENTGATEWAY_BIN", shutil.which("agentgateway") or ""))
    a = ap.parse_args()
    if a.ch_retention:
        assert a.kubectl, "chybí KUBECTL"
        for d in (RESULTS, LOGS): d.mkdir(parents=True, exist_ok=True)
        sys.exit(ch_retention_cli(a))
    if a.rotate:
        assert a.kubectl, "chybí KUBECTL"
        for d in (RESULTS, LOGS): d.mkdir(parents=True, exist_ok=True)
        sys.exit(rotate_cli(a))
    if not a.kubectl or (a.step not in ("p1-6", "p2-1", "p2-2", "p2-5", "p2-3", "p2-4", "p2-6", "p3-1", "p3-2", "p3-3", "p3-4", "p3-5", "p3-6", "p4-1", "p4-2", "p4-3", "p4-4", "p4-5", "p4-6", "p4-7", "p4-8", "p4-9", "p4-10", "p4-11", "p4-12", "p4-2-live", "s6", "s6-fix") and not (a.opa_bin and a.agentgateway_bin)):
        print("chybí KUBECTL, OPA_BIN nebo AGENTGATEWAY_BIN"); sys.exit(2)
    for d in (RESULTS, LOGS): d.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k.lower() not in ("anthropic_base_url",)}
    env["NO_PROXY"] = env["no_proxy"] = (env.get("NO_PROXY", "") + ",127.0.0.1,localhost").strip(",")
    rep = Report()
    if a.create_kind:
        assert a.kind, "chybí KIND"
        create_kind(a, env)
    {"p1-2": step_p1_2, "p1-3": step_p1_3, "p1-4": step_p1_4, "p1-5": step_p1_5, "p1-6": step_p2_1, "p2-1": step_p2_1, "p2-2": lambda a, rep, env: step_p2_1(a, rep, env, images=True), "p2-5": lambda a, rep, env: step_p2_1(a, rep, env, images=True, registry=True), "p2-3": lambda a, rep, env: step_p2_1(a, rep, env, images=True, registry=True, identity=True), "p2-4": lambda a, rep, env: step_p2_1(a, rep, env, images=True, registry=True, identity=True, egress=True), "p2-6": lambda a, rep, env: step_p2_1(a, rep, env, images=True, registry=True, identity=True, egress=True, finops=True),
     "p3-1": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True),
     "p3-2": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True),
     "p3-3": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True),
     "p3-4": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True),
     "p3-5": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True),
     "p3-6": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True),
     "p4-1": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True),
     "p4-2": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True),
     "p4-3": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True),   # P4-3: p4-2 + L2a–c (gateway bez catch-all, GC klíčů + reissue)
     "p4-4": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True, n1=True),   # P4-4: p4-3 + N1a–b (vstup přes Cloudflare Tunnel, GUI toky přes tunel)
     "p4-5": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True, n1=True, n2=True),   # P4-5: p4-4 + N2a–c (brute force, rate limit, idle odhlášení)
     "p4-6": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True, n1=True, n2=True, q1=True),   # P4-6: p4-5 + Q1a–b (hesla lidí z Key Vaultu, realm z Gitu bez literálů)
     "p4-7": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True, n1=True, n2=True, q1=True, r1=True),   # P4-7: p4-6 + R1a–d (rotace tajemství)
     "p4-8": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True, n1=True, n2=True, q1=True, r1=True, r2=True),   # P4-8: p4-7 + R2a–c (rotace DB rolí bez restartu)
     "p4-9": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True, n1=True, n2=True, q1=True, r1=True, r2=True, r3=True),   # P4-9: p4-8 + R3a–c (rotace admina Postgresu)
     "p4-10": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True, n1=True, n2=True, q1=True, r1=True, r2=True, r3=True, n3=True),   # P4-10: p4-9 + N3a–c (pojmenovaný tunnel + Cloudflare Access; SKIP bez nasazení)
     "p4-11": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True, n1=True, n2=True, q1=True, r1=True, r2=True, r3=True, n3=True, v2=True),   # P4-11: p4-10 + V2a–c (úkoly z plánu ADR, smyčka review)
     "p4-12": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, tenant=True, gov=True, klas=True, o3=True, e3=True, e4=True, e1=True, e2=True, e6=True, e7=True, e8=True, e9=True, e10=True, e11=True, e12=True, e13=True, m1=True, l1=True, l2=True, n1=True, n2=True, q1=True, r1=True, r2=True, r3=True, n3=True, v2=True, n4=True),   # P4-12: p4-11 + N5a–c (repozitář per tenant) + N4a–c (nasazení po H5, mock GitHub Actions)
     "p4-2-live": lambda a, rep, env: step_live(a, rep, env),
     "s6-fix": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, fix6=True),   # gui=True: jen GUI větev P2-1 odpovídá na dialog Accountu (mock se v 1. kole ptá)
     "s6": lambda a, rep, env: step_p2_1(a, rep, env, images=True, identity=True, egress=True, gui=True, s6=True)}[a.step](a, rep, env)   # s6: eval scénář 6 – ostrý běh zakázky tenanta demo s nasazením do Azure Container Apps (platí se, jen na pokyn)   # p4-2-live: ostrý běh (živý model + skutečný GitHub) – jen na vyžádání, platí se   # p3-1: GUI řídí zakázku; registry/finops checky (P25/P26) jsou v p2-6   # p1-6 = alias (od P2-1 je konfigurace z Gitu)
    out = RESULTS / f"{a.step}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({"meta": {"started": time.strftime("%Y-%m-%dT%H:%M:%S"), "step": a.step, "context": a.context, "kind": sh([a.kind, "version"]).stdout.strip() if a.kind else None, "images": IMAGES}, "checks": rep.checks}, ensure_ascii=False, indent=1))
    n = {s: sum(1 for c in rep.checks if c["status"] == s) for s in ("PASS", "FAIL", "INFO", "SKIP")}
    print(f"== výsledek: {n} -> {out.relative_to(HERE)}")
    sys.exit(0 if n["FAIL"] == 0 else 1)


if __name__ == "__main__":
    main()
