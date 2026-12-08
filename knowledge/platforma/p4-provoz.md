---
tema: P4 – provoz platformy se zákazníkem po P3 (položky po jedné, každá PR + měření na AKS)
naposledy_overeno: 2026-12-04
---

# P4 – provoz

**Závěr:** P3 skončilo uzavřením P3-6 (2026-11-01). P4 nemá pevný checklist – Adam zadává položky po jedné; kandidáti vycházejí
z [p3-zakaznik.md](p3-zakaznik.md) „Co zůstává zjednodušené i v P3“. Postup práce stejný: větev → `measure` s `e2e=p4-n` → PR → merge → cluster `stop`.

## Kroky

| Krok | Co | Stav |
|---|---|---|
| **P4-1** Obnova mandátu z GUI | mandát role = access token člověka (30 min) – role bez HITL před sebou jednala bez mandátu (E2 nález 5); Keycloak `act` nepomůže ani po GA | ✅ 2026-11-01 AKS 79/79 + 14 INFO (`measure` run 41297792885, 4 běhy) |
| **P4-2** Ostrý běh s živým modelem a GitHubem | klíč modelu i PAT jen v Key Vaultu a jen v gateway; zakázka s flagem `live` z GUI; zapojení měřitelné bez tajemství | ✅ kód 2026-11-01, měření AKS 2026-11-02 **82/82 + 15 INFO** (`measure` run 41366091027); ostrý běh `p4-2-live` na vyžádání (ostrá tajemství v Key Vaultu) |
| **P4-3** Připravenost na ostrý provoz (nálezy P4-2) | gateway bez catch-all mocku (neznámý alias → 404), úklid klíčů gateway i pro pozastavené zakázky + obnova při resume, selhání publikace na GitHub jako rozhodovací bod `publikace` místo FAILED | ✅ 2026-11-02 AKS **84/84 + 17 INFO** (`measure` run 41438707088, 4 běhy) |
| **P4-4** Vstup do platformy přes Cloudflare Tunnel | GUI a AG-UI dostupné zvenčí přes sidecar `cloudflared` u aplikace (žádná veřejná IP/LB, egress jen :7844); veřejný listener nese jen GUI + AG-UI; měření přes tunel místo `kubectl port-forward`; Ingress jako záloha | ✅ 2026-11-02 AKS **86/86 + 17 INFO** (`measure` run 41533916279, 8 běhů); quick tunnel pro měření, pojmenovaný tunnel + Access na vyžádání |
| **P4-5** Zabezpečení veřejného vstupu | brute-force detekce Keycloaku, rate limit přihlášení na veřejném listeneru, audit přihlášení s hashem IP, idle odhlášení GUI a keepalive mandátu jen při aktivitě | ✅ 2026-11-03 AKS 89/89 + 18 INFO, 4 běhy |
| **P4-6** Hesla lidí mimo Git | hesla lidí harnessu (adam, bea, platform-admin, probe) z Key Vaultu přes ESO; realm JSON z Gitu nese jen placeholdery `${KC_HUMAN_PW_*}`, běžící realm otočí harness admin API | ✅ 2026-11-04 AKS 90/90 PASS + 19 INFO, 3 běhy |
| **P4-7** Rotace tajemství jako provozní postup | nová verze v Key Vaultu → ESO force-sync → konzument (Keycloak admin API, restart aplikace/paměti/governance); workflow `rotate`, bez dev literálů a bez znalosti starého hesla | ✅ 2026-11-04 AKS 93/93 PASS + 20 INFO, 1 běh |
| **P4-8** Rotace bez restartu | Secrety s hesly DB rolí jako soubory v podech (kubelet je obnoví), aplikace sleduje soubor a dělá ALTER ROLE, paměť a Governance MCP čtou DSN ze souboru při každém spojení | ✅ 2026-11-05 AKS 96/96 PASS + 21 INFO, 4 běhy |
| **P4-9** Rotace admina Postgresu | heslo admina Flexible Serveru jako provozní postup: ARM PATCH (identita Actions) → nová verze v Key Vaultu → ESO → nové pody Keycloaku, gateway a aplikace; poslední „ruční postup“ z tabulky P4-7 | ✅ 2026-11-05 AKS 98/98 PASS + 22 INFO, 2 běhy |
| **P4-10** Pojmenovaný tunnel + Cloudflare Access | stálá adresa GUI (`platform.<doména>`; do 2026-11-24 `platforma.`), Access před hostname (e-mail OTP pro lidi, service token pro harness/operátora), origin ověřuje Access JWT (obrana při obejití Cloudflare); quick tunnel zůstává pro měření bez účtu | ✅ 2026-11-06 AKS 100/100 PASS + 23 INFO, 3 běhy – nasazeno na `platforma.autonomous.place` (workflow `cloudflare`), N3a/N3b PASS proti skutečnému Access; nález L2b (re-registrace klíčů gateway) opraven |
| **P4-11** Úkoly z plánu ADR + smyčka Review → Implementace | Architekt zapíše plán strojově (`artifacts/ukoly.json`, 1–4 úkoly), Vývojář běží per úkol, Reviewer per úkol a kolo (≤ 2), `changes_requested` → oprava podle review; PR jednou po review všech úkolů; nevyřešený verdikt vidí člověk v H4 | ✅ 2026-11-20 AKS 101/101 PASS + 24 INFO + 1 SKIP, 2 běhy – V2a/V2b PASS (2 úkoly, smyčka `changes_requested` → oprava → `ok`, PR jednou); nález: L1c s ostrými tajemstvími v Key Vaultu = SKIP |
| **P4-12** Repozitář per tenant + nasazení zakázky do Azure po H5 | (a) zakázka zákazníka nesmí do veřejného `akczcz/adam`: tenant v `tenants.yaml` nese `github_repo` (soukromé repo pod `akczcz`), rolegen z toho generuje autorizaci routy gateway, aplikace publikuje do repa tenanta; (b) H5 dnes = jen rozhodnutí PDP (`deploy` executor nic nenasadí, dogfooding deploy = merge); executor po H5 spustí GitHub Actions `deploy-zakazka` (`workflow_dispatch` přes routu `github.platform.internal`), ten postaví obraz ze `zakazky/<id>/` v ACR a nasadí Azure Container Apps; URL a stav zpět do ledgeru (`DEPLOYED`) a na kartu zakázky; selhání = bod `nasazeni` (opakovat / pozastavit) | ✅ **změřeno 2026-12-04** (`measure e2e=p4-12`: 107 PASS / 0 FAIL / 25 INFO / 1 SKIP, N5a–c + N4a–c nad mock GitHub Actions, run 47247027958); Terraform ACA nasazen (`cae-platform-dev`, `id-zakazky-deploy-akcz`, Log Analytics), PAT platí pro obě repa (preflight `live-sync` 200/200); ✅ **ostře ověřeno 2026-12-04 eval scénářem 6** (S6-12040955: PR a merge jen v soukromém repu tenanta `demo`, H5 → `deploy-zakazka` 47363521916 → Container App `zak-s6-12040955` s `/health` 200, merge → URL 3 min 4 s; nálezy 24–29 v [eval-scenare.md](../organization/eval-scenare.md#nálezy-ze-scénáře-6-2026-12-04-s6-12040955--dokonceno-nasazeno-do-azure-container-apps): prázdné repo tenanta 409, ztracené schválení po Resume, identita runneru bez AcrPull) |
| kandidát | mTLS mesh uvnitř clusteru (zbytek plaintextu mezi službami) | ⬜ |
| kandidát | realm per tenant (vlastní IdP federace zákazníka) | ⬜ |
| kandidát | SLA reporting (smluvní pohled místo timerů) | ⬜ |

## P4-1 Obnova mandátu z GUI

**Rozhodnutí:** mandát („jedná jménem“) zůstává `sub` schvalovatele + `azp` klienta role z Keycloak V2 exchange v podu (P3-6 E2). Co se mění:
aplikace drží **poslední známý mandát** zakázky mimo stav workflow – dá ho založení, každé schválení a **obnova z GUI**; před startem role vybere
ten a vypršelý nepoužije (role běží bez mandátu, ale **viditelně**: ledger `MANDAT missing`, GUI karta „Role bez mandátu“ s tlačítkem). Živý mandát
držitele, který má GUI otevřené, se prodlužuje sám (keepalive každých 30 s, když zbývá < 10 min); **vypršelý mandát obnoví jen člověk kliknutím** –
automatická resuscitace by z přítomnosti v GUI dělala souhlas.

| Varianta | Proč ne / proč ano |
|---|---|
| Keycloak delegace `act` | preview; GA (27.0) nezruší souhlas per session ani 1 actor/login ([identity/keycloak.md](../identity/keycloak.md)) |
| offline / refresh token člověka v aplikaci | aplikace by držela dlouhodobý credential člověka – mandát bez člověka; proti Q6 |
| blokující HITL „obnov mandát“ před každou rolí | zastaví autonomii; degradace s viditelností + obnova z GUI zachová tok, stricter policy může přijít z OPA (high-risk profil → vyžadovat mandát) |
| **poslední známý mandát + obnova/keepalive z GUI** (zvoleno) | token žije jen 30 min, pochází vždy od přihlášeného člověka, GUI = místo, kde člověk je |

Tok: GUI → `POST /agui/threads/<id>/mandat` (token člověka tenanta zakázky; tenant platform 403) → aplikace `subject_set` (soubor 0600 na PVC,
ledger `MANDAT` bez tokenu) → `agent_run` → Secret podu `P0_SUBJECT_TOKEN` → exchange v podu (E2) → paměť `on_behalf_of`, `org.agents.on_behalf_of`.
Měření `tools/harness_p1_k8s --step p4-1` (M1a–c): vypršení se simuluje `POST /_mandat/expire` (plynutí času), ne čekáním 30 min.

Výsledek: **79/79 + 14 INFO** (`measure` run 41297792885, 4 běhy; detail a tabulka běhů v [harness README](../../tools/harness_p1_k8s/README.md#p4-1-m1--obnova-mandátu-z-gui-2026-11-01-aks---step-p4-1--p3-6--m1ac)).
Ověřeno: vypršelý mandát = role bez mandátu **viditelně** (ledger `MANDAT missing`, GUI karta), kliknutí obnoví, keepalive prodlouží jen živý mandát
držitele, další role (architekt) jedná s obnoveným mandátem (`sub` adam v exchange podu, `org.agents.on_behalf_of`).

Nálezy:

- **Stav v modulu aplikace = jedna kopie modulu, jedna replika.** Aplikace běží jako `__main__`, líný `import app` z aktivit rolí vytvořil druhou kopii
  modulu s vlastním slovníkem mandátů a přepsal callbacky AG-UI → obnova z GUI šla jinam, než odkud role čtou (běh 2). Opraveno aliasem
  `sys.modules["app"]`. Důsledek pro návrh: Deployment aplikace má `replicas: 1` (Recreate); škálování aplikace vyžaduje mandát ve sdíleném úložišti
  (Dapr state / Postgres) – kandidát, až bude potřeba víc replik.
- **Registr agentů drží poslední běh role**, ne historii: Account po odpovědi na dialog běží druhé kolo už s obnoveným mandátem → `on_behalf_of` adam.
  Otázka „kdo kdy jednal bez mandátu“ se odpovídá z ledgeru (`MANDAT`, `ROLE_POD`), ne z registru (běh 3).
- Měřicí: Playwright v `measure.yml` jen pro `p3-*` (běh 1), kolize prefixu `data-testid` v GUI (U1b), stará hodnota v GUI prošla kontrolou keepalive
  (M1c), pád port-forwardu aplikace během GUI části (E13b/c, harness ho obnoví) – vše v harness README.

## P4-2 Ostrý běh s živým modelem a GitHubem

**Rozhodnutí:** ostrý běh je **vlastnost zakázky** (flag `live` při založení z GUI, neměnný), ne režim clusteru. Mocky zůstávají pro měření
a ostatní zakázky; živé API modelu i GitHub jsou **jen za gateway** a tajemství (klíč modelu, PAT) vidí **jen gateway** – z Key Vaultu přes ESO,
nikdy aplikace, pod role, Git ani harness. Zapojení se měří bez ostrých tajemství: skutečný upstream odpoví 401 (= cesta, TLS a vložení
tajemství fungují), ostrý běh pak jen vymění hodnoty v Key Vaultu.

| Varianta | Proč ne / proč ano |
|---|---|
| přepnutí celého clusteru (env gateway `LLM_UPSTREAM_URL` → živé API, `P0_GITHUB_API` → api.github.com) | změna v Gitu + Flux na každý ostrý běh; mocky pro měření by zmizely; PAT by musel do aplikace |
| PAT a klíč v aplikaci (Secret z ESO) | aplikace by tajemství mohla zalogovat nebo předat podu; veřejné CA do bundle aplikace; porušuje „tajemství jen v gateway“ (P2-4 git token) |
| ostrý běh z Adamova Macu s env proměnnými (jako 2026-10-24) | tajemství v shellu člověka, mimo platformu; neměřitelné z CI |
| **flag zakázky + alias modelu + routa GitHub v gateway** (zvoleno) | per zakázka, bez redeploye; alias `live-<model>` → `$LLM_LIVE_URL`; listener `github.platform.internal` → `api.github.com` s `backendTLS`, `urlRewrite`, `backendAuth` (PAT ze souboru ESO, watched) a autorizací jen na repozitář platformy (PEP: PAT nejde použít jinde) |

```mermaid
flowchart LR
  GUI[GUI: založení s „Ostrý běh“] --> APP[aplikace zakázky<br/>live=true v ZAKAZKA_START]
  APP -->|P0_MODEL=live-claude-…| POD[pod role Kata]
  POD -->|/v1/messages| GW[agentgateway 4100]
  GW -->|alias live-* → $LLM_LIVE_URL<br/>x-api-key z Key Vaultu| ANT[api.anthropic.com]
  GW -->|alias * → mock-upstream| MOCK[mock-upstream]
  APP -->|CONNECT 3128, SNI github.platform.internal<br/>bez tokenu| GWE[agentgateway listener github]
  GWE -->|/api/repos/akczcz/adam/* → api.github.com<br/>Authorization: Bearer PAT ze Secretu ESO| GH[api.github.com]
  KV[(Key Vault<br/>anthropic-api-key, github-token)] -->|ESO 1 h| GW
  KV -->|ESO 1 h| GWE
```

Pody rolí GitHub nepotřebují (PR vzniká z artefaktů přes data API aplikace, git sonda jede dál proti mock gitu), proto `github.platform.internal`
není v `egress_allow` rolí ani v srt. Rozpočty, klíče per role × zakázka a ledger gateway platí pro živý alias stejně jako pro mock –
strop zakázky je i strop ostrého běhu. Měření: `--step p4-2` = p4-1 + **L1a–c** (zapojení bez tajemství, flag viditelně, viditelné selhání
bez klíče), `--step p4-2-live` = **V1a–c** (předletová kontrola 200/200, zakázka z GUI jako člověk, issue/PR/merge ověřené z veřejného
GitHub API, útrata a mandát).

Výsledek měření: **82/82 + 15 INFO** (`measure` run 41366091027, 9 běhů, 2026-11-02). Nálezy (detail v [README harnessu](../../tools/harness_p1_k8s/README.md#p4-2-l1v1--ostrý-běh-s-živým-modelem-a-githubem-2026-11-01-aks---step-p4-2--p4-1--l1ac---step-p4-2-live--p3-1--v1ac)):
(1) autorizace routy musí povolit i `GET /repos/<repo>` bez lomítka (předletová kontrola; cizí repozitář dál 403); (2) bez ostrého PAT skončí zakázka
live po selhání role na `publish_issue` 401 → instance **FAILED** s příčinou ve `failureDetails`, bez retry/HITL – pro ostrý provoz kandidát „publikace
selhala“ jako interrupt; (3) aplikace s ~280 zakázkami v ledgeru stála desítky sekund: `GET /threads` volal pro každou zakázku synchronní gRPC na Dapr
a filtroval celý ledger v async handleru, k tomu harness stahoval celý ledger (desítky MB) při každém dotazu – padala readiness proba, GUI i doručení
výsledku podu role → seznam threadů a stav z Dapru ve vláknech, ledger přírůstkově; architektonicky patří stav instancí do indexu (state store), ne do
N dotazů na Dapr při načtení seznamu; (4) ConfigMap klíčů gateway je u limitu 1 MiB (1365 klíčů, 147 SUSPENDED instancí drží klíče) – kandidát GC i pro pozastavené zakázky;
(5) **alias modelu dvakrát = tichý mock**: pod role dostal `P0_MODEL=live-<model>` a sdílený kód Agent SDK přidal prefix podruhé → gateway alias
`live-live-…` nenašla a request spadl do catch-all `*` = mock upstream; role „uspěla“ a zakázka označená jako ostrý běh by tiše běžela na mocku
(odhalil check L1c, který čekal viditelné selhání na 401). Oprava: prefix idempotentní, `AGENT_RUN.model` = model skutečně poslaný do gateway,
L1c/V1c ho vyžadují u každé role. **Pro ostrý provoz: catch-all `*` → mock do produkční gateway nepatří – neznámý alias má skončit 404.**

### Postup ostrého běhu (jen na vyžádání, platí se)

1. Adam nastaví v Key Vaultu platformy (Terraform `azurerm_key_vault.kv`) ostré hodnoty (portál nebo `az keyvault secret set`, nikdy do Gitu ani do chatu):
   `anthropic-api-key` (klíč workspace s limitem útraty) a `github-token` (fine-grained PAT **jen** na `akczcz/adam`: Contents RW, Issues RW,
   Pull requests RW; platnost 1 den). Terraform je nepřepíše (`ignore_changes`).
2. Synchronizace ESO (do 1 h, nebo vynutit: Actions → `cluster` → **`live-sync`** = anotace force-sync na `agentgateway-secrets`,
   `agentgateway-github-token`, `zakazka-secrets`, nové pody gateway a aplikace, předletová kontrola; ručně totéž `kubectl … annotate … force-sync`
   + `rollout restart`); gateway soubor PAT sleduje (watched), klíč modelu z env Secretu vyžaduje nové pody gateway – `live-sync` to dělá.
3. Doporučení pro repozitář: ruleset na `main` „změny jen přes PR“ (merge-executor merguje PR přes API, přímý push PAT nejde) – kontrola na straně GitHubu,
   gateway hlídá jen cesty a metody.
4. `measure` s `e2e=p4-2-live` (cluster běží): V1a předletová kontrola → bez 200/200 se nic nezakládá a neutratí; jinak zakázka `<tag>-live`
   z GUI, HITL H1/H2/H4/H5 schvaluje harness jako adam s důvodem, výsledek = issue, PR a merge v `akczcz/adam` (`zakazky/<id>/NOTES.md`).
5. Po běhu: Adam PAT revokuje a klíč modelu rotuje/omezí; v Key Vaultu vrátí výchozí hodnoty (`mock-github-token`, `sk-ant-harness-mock`),
   aby další měření neplatilo za 1 token předletové kontroly.

### Ostrá zakázka ručně z GUI

Všechno jde z GitHubu (Actions → workflow `cluster`) a z Azure portálu; `kubectl` není potřeba. Scénáře, co zadat a co měřit:
[organization/eval-scenare.md](../organization/eval-scenare.md).

1. **Tajemství před startem clusteru** (Key Vault `kv-platform-dev-<suffix>`, portál → Secrets → *New version*; nikdy do Gitu ani do chatu):
   `anthropic-api-key` = klíč workspace s limitem útraty; `github-token` = fine-grained PAT jen na `akczcz/adam` (Contents RW, Issues RW,
   Pull requests RW, platnost 1 den). Když jsou hodnoty v Key Vaultu **před** startem, pody gateway nabootují s nimi a ESO ani restart netřeba.
   Stálá adresa a Access (`cloudflare-*`) jsou od P4-10 nasazené (workflow `cloudflare`), nic dalšího nastavovat. Hodnoty nastavené **až po
   startu** clusteru dostaneš do podů bez restartu clusteru: Actions → `cluster` → `action: live-sync` (ESO force-sync + nové pody gateway
   a aplikace, ~3 min, na konci předletová kontrola jako `status`).
2. **Start:** Actions → `cluster` → *Run workflow* → `action: start` (≈ 5 min AKS + Postgres, pody platformy dalších 3–5 min).
3. **Adresa a kontrola:** Actions → `cluster` → `action: status` → v *Summary* běhu je `https://platform.autonomous.place/gui – Cloudflare Access
   (nejdřív e-mail OTP), pak …`, `vstup access=True` a řádky `ostrá tajemství: model ok=True`, `github ok=True` (předletová kontrola `/_live`,
   1 token). Bez obou `ok=True` zakázku nezakládat – ostrý běh by skončil na 401 v rozhodovacím bodě `publikace` nebo u role. Pokud URL
   chybí, pod aplikace ještě startuje → `status` znovu.
4. **Přihlášení (dvě vrstvy, P4-10):** (a) Cloudflare Access na `https://platform.autonomous.place/gui`: zadat e-mail z policy *Allow*
   (ten, který šel do `cloudflare setup` jako `email`), kód z e-mailu („Your Cloudflare Access code“), session 24 h; (b) Keycloak: uživatel
   `adam` (tenant acme; `bea` = beta, `platform-admin` = governance), heslo = Key Vault secret `kc-user-adam-password` (portál → Secrets →
   aktuální verze → *Show secret value*). Idle odhlášení 30 min (P4-5). Jiný e-mail Access odmítne (403), další lidi přidá
   `cloudflare setup` s více e-maily (čárkou).
5. **Nová zakázka:** ID (např. `E1-<datum>`), rozpočet v USD (30 d), poptávka, dotazník K1–K6, zaškrtnout **Ostrý běh** → *Založit a sledovat*.
   Pak jen HITL: dialog Account (pokud se ptá), H1 zadání, H2 návrh, H4 merge, H5 nasazení – každé rozhodnutí s důvodem ≥ 10 znaků.
   Výsledek: issue → PR → merge v `akczcz/adam` (soubory `zakazky/<id>/…`), stav `Dokonceno`; cena v GUI FinOps.
6. **Po práci:** Actions → `cluster` → `action: stop` (jinak se platí uzly; Flexible Server se po 7 dnech sám zapne). PAT revokovat, klíč modelu
   omezit/rotovat, v Key Vaultu vrátit výchozí hodnoty (`mock-github-token`, `sk-ant-harness-mock`). Měření `measure` od P4-8 cluster
   zastaví samo (input `stop`, výchozí true; `false` = nechat běžet pro ruční zakázku).

## P4-3 Připravenost na ostrý provoz

**Rozhodnutí:** před prvním ostrým během (skutečná útrata, zápisy do GitHubu) uzavřít tři nálezy P4-2, které by při ostrém provozu bolely:

| Nález P4-2 | Riziko v ostrém provozu | Řešení (zvoleno) |
|---|---|---|
| (5) catch-all `*` → mock: neznámý alias modelu běžel tiše na mocku | zakázka „ostrý běh“ s překlepem v aliasu „uspěje“ zadarmo a falešně; v produkci by catch-all mířil na živé API s **cizím** nastavením (bez `params.model`, bez stropu per alias) | konfigurace gateway z rolegen má jen explicitní aliasy: `live-<model>` → `$LLM_LIVE_URL`, `<model>` → `$LLM_UPSTREAM_URL` (měřicí); **žádné `*`** – neznámý alias = 404 `model_not_found` (agentgateway 1.6 `model_router.rs`: shoda přesná / `*` / prefix / suffix; ověřeno ve zdrojáku 2026-11-02) |
| (4) ConfigMap klíčů gateway 45 KB pod limitem 1 MiB – 147 SUSPENDED instancí drželo klíče | 422 při vydání klíčů další zakázce = celá platforma přestane spouštět role | GC maže i klíče zakázek **SUSPENDED** starších TTL (pozastavená neutrácí); `issue()` při dalším běhu role (resume) zjistí, že hodnoty v OpenBao existují, ale v ConfigMapě chybí → **znovu zaregistruje** tytéž hodnoty (stejné hashe, rozpočty ze šablony + strop, sonda na všech replikách, ledger `GATEWAY_KEYS_REISSUED`) |
| (2) publikace bez PAT → instance FAILED bez eskalace | v ostrém běhu stačí výpadek GitHubu, vypršelý PAT nebo 422 a zakázka za peníze skončí mrtvá; opakovat jde jen ručně z Dapru | aktivity `publish_issue`/`publish_pr`/merge v `executor` vracejí `{error}` (ledger `PUBLISH_FAILED`) a orchestrátor otevře rozhodovací bod **`publikace`** (interrupt AG-UI, karta „Publikace selhala“ s chybou): schválení s důvodem = opakovat, zamítnutí/timeout = Pozastaveno; token vázaný na hash publikovaného artefaktu; nová verze orchestrátoru (E6 snímek) |

| Varianta (publikace) | Proč ne / proč ano |
|---|---|
| Dapr retry policy na aktivitě | řeší jen přechodný výpadek; 401/422 opakuje naslepo, člověk se nedozví nic |
| automatický retry s backoffem v aktivitě | totéž, navíc skrývá stav před GUI; nesedí k T6 (rozhodnutí s důvodem) |
| **rozhodovací bod `publikace`** (zvoleno) | stejný mechanismus jako `rozpocet` (HITL s důvodem, SLA 4 h, eskalace provozu); opakování = tatáž aktivita, zamítnutí = Pozastaveno; druhé selhání = nový interrupt (`…:1`), ne tichá smyčka |

| Varianta (klíče) | Proč ne / proč ano |
|---|---|
| Secret místo ConfigMap | stejný limit 1 MiB; řeší nic |
| ConfigMap per zakázka / shardování | sidecar merge by četl N ConfigMap; víc zápisů, víc stavů; limit se jen odsune |
| **GC i SUSPENDED + opětovná registrace** (zvoleno) | velikost ConfigMapy ~ aktivní zakázky; pozastavená zakázka nic neztrácí (hodnoty v OpenBao, útrata v budget_usage), při resume ~ 1 min navíc na propagaci |

Měření `--step p4-3` = p4-2 + **L2a–c**; L1c upraveno: bez ostrého PAT skončí zakázka live na bodu `publikace` (GUI: opakovat → znovu 401 →
zamítnout → Pozastaveno), ne FAILED.

Výsledek měření: **84/84 + 17 INFO** (`measure` run 41438707088, 4 běhy, 2026-11-02). Nálezy (detail v [README harnessu](../../tools/harness_p1_k8s/README.md#p4-3-l2--připravenost-na-ostrý-provoz-2026-11-02-aks---step-p4-3--p4-2--l2ac-l1c-upraveno)):
(1) první GC po změně odebral **203 pozastavených zakázek / 1015 klíčů** (ConfigMap z 1 MB na ~290 kB) – pozastavené stopy z měření držely
klíče měsíc; obnova klíčů při dalším běhu role prošla (stejné hashe z OpenBao, sonda 200, role bez 401); (2) snímků orchestrátoru přibývá s každou
změnou (tři) – drain starých verzí je provozní povinnost, harness vybírá testovacího kandidáta podle značky, ne podle abecedy; (3) druhé selhání
publikace nad týmž artefaktem = nový interrupt (`…:1`), jinak run AG-UI po rozhodnutí považuje bod za vyřešený; (4) aktivity publikace vracejí
`{error}` místo výjimky – mírnější kontrakt i pro instance starších verzí (bez bodu `publikace` by pokračovaly); (5) tři pády měřicí cesty, ne
platformy: zakázka z API dostala otázky Account, okno logu gateway 40 min, pasivní čekání GUI bez keepalivu (podruhé – nález 8 P4-2) a potřetí
navigace GUI po dotazech do DB (běh 3) – měřicí cesta runner → `kubectl port-forward` → AKS je nejslabší článek měření, kandidát Ingress s interní CA.

## P4-4 Vstup do platformy přes Cloudflare Tunnel

**Rozhodnutí (Adam, 2026-11-02):** vstup pro lidi (GUI, AG-UI) zvenčí přes **Cloudflare Tunnel** – `cloudflared` jako sidecar u podu aplikace zakázky,
který míří jen na **veřejný listener** aplikace (port 8011: `/gui`, `/agui/*`, `/health`). Interní API aplikace (`/zakazky/*` schvalování bez tokenu,
`/_debug`, `/_live`, `/_wf`, `/_mandat`, `/_gateway_keys`) zůstává na 8010 uvnitř clusteru – veřejný listener je **druhá aplikace FastAPI ve stejném
procesu**, ne proxy s filtrem cest (nic se nedá „zapomenout“ ve filtru). Ingress s veřejnou IP zůstává záložní variantou, kdyby tunnel nešel použít.

| Varianta | Cena a provoz | Bezpečnost | Proč ne / proč ano |
|---|---|---|---|
| **Cloudflare Tunnel sidecar** (zvoleno) | zdarma (Zero Trust Free), bez LB a veřejné IP (~0 Kč/měs. navíc), bez certifikátů (TLS na edge Cloudflare) | žádný otevřený inbound port, egress jen :7844; Cloudflare Access (SSO, service tokeny) před aplikací zdarma do 50 uživatelů | jednoduché, odpovídá „dočasný/dev“ provozu; závislost na Cloudflare, trycloudflare hostname náhodný |
| AKS app routing (managed nginx Ingress) + cert-manager | Standard LB + veřejná IP (jednotky USD/měs.), DNS a certifikát (Let's Encrypt nebo interní CA) | veřejná IP = cíl skenů; WAF a rate limit řešit zvlášť (NGINX, Azure Front Door = další cena) | plná kontrola, žádná třetí strana; víc infrastruktury a nákladů pro dev |
| Private Link / VPN | privátní endpoint + klient VPN | nejbezpečnější | runner GitHubu ani zákazník se nedostanou bez VPN; pro měření nepoužitelné |

**Fakta (Cloudflare docs, zdrojové soubory `cloudflare/cloudflare-docs` na GitHubu, ověřeno 2026-11-02):**
- Cloudflare Tunnel je součást Zero Trust (i Free): limit **1 000 tunelů na účet, 25 aktivních replik na tunel**, publikované aplikace omezené
  jen 1 MB konfigurace (`account-limits.mdx`). Access: 500 aplikací, **50 service tokenů**, 50 IdP (tamtéž). Limit 50 uživatelů Zero Trust Free:
  neověřeno zde (plán Cloudflare, ne docs limitů).
- Egress `cloudflared`: **port 7844 TCP (http2) nebo UDP (quic)** na `region1/region2.v2.argotunnel.com`; port 443 jen pro volitelné funkce
  (update, features) – bez něj loguje chybu, běží dál (`tunnel-with-firewall.mdx`). Sidecar používá `--protocol http2` (TCP; UDP přes
  NetworkPolicy/NAT nejistý).
- Service tokeny Access: hlavičky `CF-Access-Client-Id` / `CF-Access-Client-Secret` (`service-tokens.mdx`) – cesta pro harness, až bude před
  hostname Access policy.
- Quick tunnel (`cloudflared tunnel --url …`, `*.trycloudflare.com`): bez účtu, hostname náhodný per start, bez SLA a bez Access; určený pro test,
  ne provoz – **spekulace/paměť, stránku docs se nepodařilo stáhnout** (zkontrolovat před ostrým použitím).
- Obraz `cloudflare/cloudflared:2026.10.7` (Docker Hub 2026-11-02); oficiální obraz je bez shellu → vlastní obraz `cloudflared` (statická binárka nad
  busyboxem), aby sidecar při startu volil režim podle `TUNNEL_TOKEN` (`quick` → quick tunnel, jinak pojmenovaný tunnel; token jen v env, ne v argumentech).

Tok: člověk → `https://<hostname>` (Cloudflare edge, TLS) → tunnel :7844 → sidecar `cloudflared` → `127.0.0.1:8011` (veřejný listener) → GUI / AG-UI
(přihlášení Keycloak přes aplikaci, tokeny jako dosud). Tajemství: `cloudflare-tunnel-token` a `cloudflare-tunnel-hostname` v Key Vaultu (Terraform
s výchozím `quick`, `ignore_changes`) → ESO → Secret `cloudflare-tunnel` → env sidecaru. Měření (`--step p4-4` = p4-3 + **N1a–b**): veřejná URL ze
Secretu nebo z logu sidecaru, GUI klient harnessu jde přes tunel (všech 14 toků), N1a = hranice veřejného listeneru (GUI 200, AG-UI bez tokenu 401,
interní cesty 404, `cf-ray`), N1b = SSE run přes Cloudflare.

Výsledek měření: **86/86 + 17 INFO** (`measure` run 41533916279, 8 běhů, 2026-11-02). Nálezy (detail v [README harnessu](../../tools/harness_p1_k8s/README.md#p4-4-n1--vstup-přes-cloudflare-tunnel-2026-11-02-aks---step-p4-4--p4-3--n1ab-gui-toky-přes-tunel)):
(1) sidecar bez CA certifikátů padal a **pád sidecaru shodil readiness celého podu aplikace** – pomocný kontejner u kritického podu musí selhávat
měkce (smyčka, žádná readiness proba), jinak je SPOF; (2) quick tunnel dostane **po každém restartu podu nový hostname** – pro měření harness URL
hledá znovu, pro provoz je nutný pojmenovaný tunnel (stálý hostname ze Secretu); (3) hranice veřejného listeneru drží (interní API přes tunel 404,
AG-UI bez tokenu 401); (4) čtení Key Vaultu z runneru jednou naráz selhalo a samo se vrátilo – měřicí cesta runner → Azure není deterministická,
harness teď chyby `az keyvault` loguje; (5) zapomenutá instance Playwrightu po výjimce blokovala další toky – klient si po sobě uklízí;
(6) tunel ukončovaného podu žije po `delete pod` ještě chvíli a odpovídá 200 → URL vždy z nejnovějšího běžícího podu, 5xx od Cloudflare = nová URL;
rolling restart s pojmenovaným tunelem (až 25 replik `cloudflared`) tento problém nemá. Tři ze sedmi neúspěšných běhů byly chyby v obnově URL
v GUI klientovi harnessu, ne platformy – cena za quick tunnel bez stálého hostname.

### Postup pojmenovaného tunelu s Access

Hotovo jako **P4-10** (níže): objekty v Cloudflare zakládá workflow `cloudflare`, nasazeno na `platforma.autonomous.place` (2026-11-06).

## P4-5 Zabezpečení veřejného vstupu

**Rozhodnutí:** jakmile je GUI dostupné z internetu (P4-4), musí přihlášení odolat hádání hesel a zapomenuté relaci i bez Cloudflare Access
(ten přijde s pojmenovaným tunelem). Čtyři vrstvy, každá jiný útok:

| Vrstva | Co | Nastavení | Proti čemu |
|---|---|---|---|
| Keycloak brute-force detekce (realm `p0`, z Gitu přes admin API – `--import-realm` existující realm nemění) | dočasný zámek účtu po selháních, **ne trvalý** (trvalý zámek = DoS na cizí účet) | `failureFactor` 5, `waitIncrementSeconds` 60 → `maxFailureWaitSeconds` 900, okno 12 h, quick login 1 s | hádání hesla jednoho účtu z mnoha IP |
| Rate limit na veřejném listeneru aplikace (`/agui/login`, `/agui/refresh`) | 20 požadavků/min na IP (`CF-Connecting-IP` za Cloudflare), 300/min celkem → 429 + `Retry-After: 60`, ledger `LOGIN_RATE_LIMITED` | jen veřejný listener; interní API bez limitu | sprejování hesel přes mnoho účtů z jedné IP, zahlcení Keycloaku |
| Audit přihlášení | ledger `GUI_LOGIN` s `ok`, `via` (cloudflare/internal), `ip_hash` (sha256, 12 znaků – žádná osobní data) | – | důkaz pro incident, bez uchovávání IP |
| Idle odhlášení GUI + keepalive jen při přítomnosti | bez aktivity člověka (myš, klávesy, dotyk) 30 min → token zahozen, přihlašovací stránka to říká; keepalive mandátu (P4-1) jen při aktivitě posledních 10 min | `sessionStorage.agui_idle_s` = testovací přepsání | zapomenutá záložka na veřejném počítači; riziko P4-1 „záložka drží mandát navždy“ |

Varianty, které nepřišly: Cloudflare WAF/rate limiting (Free: základní pravidla ano, ale neřeší interní vstup a vazbu na audit platformy; doplní
to, ne nahradí); trvalý zámek účtu (útočník zamkne správného uživatele); limit v Keycloaku místo v aplikaci (Keycloak neumí per-IP limit bez
proxy). Měření `--step p4-5` = p4-4 + **N2a–c** (účet `probe` jen pro zámek – lidé harnessu se zamykat nesmí; `kc_ensure` zámky na začátku běhu maže).

Výsledek měření: **89/89 PASS + 18 INFO** (`measure` run 41694231750, 2026-11-03, 4 běhy). Nálezy (detail v README harnessu):

1. **Admin token Keycloaku žije 60 s** – operátorské skripty si berou čerstvý token na každé volání admin API, ne jeden na začátku.
2. **Rate limit platí i pro vlastní měření** – všechna přihlášení GUI toků jdou přes tunel z jedné IP runneru; harness drží pod limitem a čeká na čisté okno.
3. **Quick-login zámek je rychlejší než `failureFactor`** – selhání < 1 s po sobě zamknou účet už po 2. pokusu (`quickLoginCheckMilliSeconds`),
   další pokusy na zamčeném účtu se nepočítají; rychlá dávka je tedy samostatná ochrana, pomalé hádání chytí `failureFactor` 5.
4. **Resume tenanta z GUI přes tunel jednou selhal rychlou HTTP chybou** (přechodná chyba cesty) a strhl s sebou dva další checky, protože
   tenant zůstal stopped – harness po 5xx/429 opakuje a při selhání dělá resume přes API; provozně: operace z GUI musí být idempotentní a opakovatelné.
5. **Ledger z gateway (ClickHouse) je eventually consistent** proti `budget_usage` gateway (řád desítek sekund) – FinOps reporty nad ledgerem
   mají číst s odstupem, rovnost s rozpočty platí až po doběhnutí exportu.

## P4-6 Hesla lidí mimo Git

**Rozhodnutí:** poslední literály hesel z Gitu – účty lidí harnessu (`adam/adam`, `bea/bea`, `platform-admin/…`, `probe/probe` v `realm-p0.json`) –
jdou stejnou cestou jako admin Keycloaku a DB role v P3-6 E9: Terraform `random_password` → Key Vault `kc-user-<jméno>-password` → ESO Secret
`keycloak-humans`. Od P4-4 je GUI na veřejné URL a hesla z Gitu by stačila komukoli, kdo repozitář přečte.

| Kdo heslo potřebuje | Odkud ho bere |
|---|---|
| Keycloak při importu realmu (prázdná DB: nový cluster, kind) | realm JSON nese `"value": "${KC_HUMAN_PW_ADAM}"` …; import dosadí env Keycloaku z `keycloak-humans` (`secretKeyRef`, optional) |
| Keycloak s existujícím realmem (AKS dnes) | import existující realm **nemění** → harness jako operátor: login heslem ze Secretu, jinak dev literál → `reset-password` admin API (jako admin v E9) |
| Harness a promo (přihlášení lidí v měření, GUI) | Secret `keycloak-humans.P0_HUMAN_PASSWORDS` přes kubectl; bez Secretu (kind, lokální fixture) dev literál = jméno |
| kind | base Secret `keycloak-humans` s dev hodnotami (jen kind; overlay AKS ho maže) |

Fakta (ověřeno 2026-11-03 ze zdroje `keycloak/keycloak` tag 26.8.1, `docs/guides/server/importExport.adoc` a
`AbstractFileBasedImportProvider.java`): realm import umí placeholdery `${NÁZEV}` pro libovolnou hodnotu realm JSON, řeší je z **env proměnných**
(`System.getenv`), bez omezení názvů; `--import-realm` existující realm přeskočí. Flux `postBuild.substitute` by `${…}` vyprázdnil – ConfigMap
`keycloak-realm` má od P2-1 anotaci `kustomize.toolkit.fluxcd.io/substitute: disabled` (ověřeno ze zdroje `fluxcd/pkg` 2026-11-03: nedefinovaná
proměnná v nestriktním režimu → prázdný řetězec, escape `$${…}`).

Varianty, které nepřišly: hesla nastavuje aplikace při startu jako DB role (dala by aplikaci práva realm-admina – zbytečně široké); Keycloak vault
SPI `${vault.…}` (jen pro client secrety, LDAP, SMTP – ne pro credentials uživatelů); účty lidí mimo realm z Gitu (federace zákazníkova IdP – kandidát
„realm per tenant"). Měření `--step p4-6` = p4-5 + **Q1a–b**.

Výsledek měření: **90/90 PASS + 19 INFO** (`measure` run 41789164120, 2026-11-04, 3 běhy: 1 pád na kontrole lokálních binárek (krok chyběl v seznamu), 2 Flux neaplikoval – overlay AKS patchuje env Keycloaku podle indexu a nové env položky indexy posunuly (Deployment invalid), 3 vše PASS; ~83 min). Nálezy (detail v README harnessu):

1. **Jeden neplatný objekt zastaví celou Flux kustomizaci** – overlay AKS patchuje env Keycloaku podle indexu, vložené env položky indexy
   posunuly a Flux přestal aplikovat vše (dry-run). Nové env na konec; patche podle indexu nahradit patchi podle jména (kandidát).
2. **Migrace hesel běžícího realmu je jednorázová** (harness otočí jen dev literál → Secret); rotaci už nasazeného hesla z Key Vaultu harness
   neumí, protože staré heslo nezná – řešení = idempotentní reset z hodnoty Secretu při každém běhu, nebo Job v clusteru po změně Secretu (kandidát).
3. Keycloak 26 vrací špatnému heslu 400 `invalid_grant` i pro uživatele realmu (ne 401); checky rozhodují „bez tokenu“.

## P4-7 Rotace tajemství jako provozní postup

**Rozhodnutí:** každé tajemství platformy má jeden postup rotace: **nová verze v Key Vaultu** (operátor – člověk `az keyvault secret set`, nebo
workflow `rotate`), **ESO force-sync** (jinak obnova do 1 h) a **krok konzumenta**. Nikdo nepotřebuje starou hodnotu ani dev literál: hesla
v Keycloaku nastavuje admin API idempotentně, admin sám se obnoví předchozí verzí tajemství z Key Vaultu (verze zná jen Key Vault), DB role
nastaví aplikace při startu. Terraform hodnoty po založení nepřepisuje (`ignore_changes`), aby rotaci nevracel.

| Tajemství (Key Vault) | Konzument | Krok konzumenta po force-sync | Výpadek | Automatizace |
|---|---|---|---|---|
| `kc-user-<jméno>-password` (lidé harnessu) | Keycloak realm p0, harness, promo | admin API `reset-password` (harness `kc_humans_sync`, idempotentní) | žádný (běžící relace platí do vypršení tokenu) | `rotate` group `keycloak-humans`, R1a |
| `keycloak-admin-password` | Keycloak realm master, harness jako operátor | přihlášení **předchozí verzí z Key Vaultu** → `reset-password`; `bootstrap-admin` CLI jen při zastaveném Keycloaku (poslední záchrana) | žádný | `rotate` group `keycloak-admin`, R1c |
| `pg-memory-app/org-reader/org-writer-password` (RLS role) | aplikace (`ALTER ROLE` při startu), paměť, Governance MCP (DSN z env) | nové pody aplikace → `DB_ROLES_SYNC` → nové pody paměti a governance | sekundy až desítky sekund (readiness) | `rotate` group `db-roles`, R1b |
| `pg-platform-password` (admin Flexible Serveru) | Keycloak, gateway, Dapr state store, aplikace (FinOps/registr) | ~~`terraform apply -replace=random_password.pg`~~ **P4-9**: ARM PATCH hesla serveru (identita Actions) → nová verze v Key Vaultu → force-sync → nové pody Keycloaku, gateway, aplikace (+ daprd) | minuty (restart tří konzumentů) | `rotate` group `pg-admin`, R3a–c |
| `anthropic-api-key`, `github-token`, `cloudflare-tunnel-*` | gateway / sidecar (env, soubor) | nová hodnota od Adama v Key Vaultu → force-sync → nové pody gateway / aplikace | sekundy | ruční postup (hodnoty mimo Terraform) |
| `cloudflare-access-client-id/secret` (service token harnessu, **P4-10**) | harness, workflow `measure` (hlavičky `CF-Access-Client-*`) – žádný pod | workflow `cloudflare` → `setup` (existující token rotuje API, nová hodnota rovnou do Key Vaultu; harness čte Secret při startu běhu, `cf_sync` force-sync) | žádný | workflow `cloudflare` (P4-10b) |
| `cloudflare-access-team-domain/aud` (**P4-10**) | aplikace (env – ověření JWT) | mění se jen při nové Access aplikaci / týmu → Key Vault → force-sync → nový pod aplikace | restart aplikace | ruční (hodnota z Cloudflare) |
| `openbao-init` (root token, recovery) | nikdo za běhu (E10 scoped operátor) | nerotuje se; rotace root tokenu = `generate-root` (kandidát) | – | – |

Fakta: Keycloak 26.8.1 `bootstrap-admin user` vyžaduje zastavené všechny uzly serveru (`docs/guides/server/bootstrap-admin-recovery.adoc`,
ověřeno 2026-11-04 ze zdroje tag 26.8.1) – za běhu je cesta „předchozí verze z Key Vaultu“ jediná bez výpadku. ESO obnoví Secret na anotaci
`force-sync` ihned (jinak `refreshInterval: 1h`). Měření `--step p4-7` = p4-6 + **R1a–d** (rotace běží až na konci běhu, restartuje aplikaci,
paměť a governance).

Varianty, které nepřišly: rotace Terraformem (`-replace` random_password) – vrací stav do Gitu/stavu Terraformu a vyžaduje `infra apply` s právy
na celou infrastrukturu; CronJob v clusteru s admin právy Keycloaku (další držitel admin hesla); dev literál jako záchrana (P4-6 ho odstranilo).

Výsledek měření: **93/93 PASS + 20 INFO** (`measure` run 41882561599, 2026-11-04, 1 běh; ~82 min, R1 ~8 min). Nálezy (detail v README harnessu):

1. **Okno rotace určuje restart aplikace** (334 s nové pody aplikace, paměť a governance 10 s; Key Vault → Secret 0,5–17 s) – rotace DB rolí
   je ~6 min bez obsluhy GUI; kandidát: nové heslo bez restartu (mount Secretu + reload) nebo dvě repliky s PDB.
2. **Předchozí verze tajemství v Key Vaultu je legitimní zdroj pro „starou hodnotu“** – admin Keycloaku se obnoví sám, bez dev literálu
   a bez odstávky; `bootstrap-admin` CLI (zastavený server) jen po ztrátě historie verzí.
3. Rotace lidí a admina je bez výpadku (běžící tokeny platí do vypršení, 30 min).

## P4-8 Rotace bez restartu

**Rozhodnutí:** okno rotace DB rolí (P4-7: ~6 min, z toho 334 s nové pody aplikace) zmizí, když konzumenti čtou tajemství **ze souboru**, ne z env:
Secrety `zakazka-finops`, `memory-db`, `governance-db` jsou v podech mountované (bez `subPath` – jinak kubelet soubor neobnoví), kubelet je po
změně obnoví do ~1 min. Aplikace sleduje soubor (poll 20 s) a při změně provede `ALTER ROLE` (ledger `DB_ROLES_SYNC trigger=file`), paměť
a Governance MCP čtou DSN ze souboru při každém spojení a při selhání (nové heslo ještě není v DB) použijí poslední funkční DSN. Env zůstává
jako záloha (kind, lokální fixture). Workflow `rotate` group `db-roles` je od P4-8 bez restartu (`restart=true` = postup P4-7).

Varianty, které nepřišly: Reloader/`stakater` operátor (rollout při změně Secretu – restart zůstává); `kubectl rollout restart` ve workflow
(totéž); Secret přes env s restartem (P4-7). Fakta: kubelet obnovuje soubory z Secretu u mountů bez `subPath` (Kubernetes docs „Mounted Secrets
are updated automatically“, zpoždění = sync period kubeletu + cache; env proměnné se neobnovují) – ověřit v měření R2 (čas Key Vault → soubor).
Měření `--step p4-8` = p4-7 + **R2a–c** (druhá rotace DB rolí v témže běhu, tentokrát bez restartu; R1b s restartem zůstává jako regrese).

**Retence ClickHouse (nález běhu 3):** PVC 4 Gi byl plný ze systémových logů ClickHouse (`trace_log` 2,3 GB; otel spany jen 20 MB) →
`NOT_ENOUGH_SPACE` → Collector po 60 s retry spany zahazoval (ledger bez 1–3 requestů). Rozhodnutí: systémové logy ClickHouse vypnuté
(`query_log` 3 dny), otel tabulky TTL 7 dní (exporter `ttl: 168h`, u starších tabulek `MODIFY TTL` z harnessu na startu běhu), kontrola E4d
(volné místo, TTL, žádné zahazování v logu Collectoru) a operátorská akce `cluster.yml clickhouse-retention`. Kandidáti: větší PVC
(managed-csi umí expanzi), Altinity operator, alert na volné místo disku. Diagnostika telemetrie bez kubectl: `cluster.yml diag`.

Výsledek měření: **96/96 PASS + 21 INFO** (`measure` run 42061788722, 4 běhy – nálezy níže). Nálezy (detail v README harnessu):

1. **Okno rotace DB rolí bez restartu 77–123 s** (aplikace 43–95 s = kubelet obnoví soubor + poll 20 s; konzumenti 0–41 s) proti ~6 min
   v P4-7 – rotace je za běhu provozu neviditelná (paměť a governance 200 po celou dobu).
2. **Strop tenanta sčítal útratu od založení** (dev tenant beta vyčerpal 20 USD po ~2 měsících) → okno 30 dní jako u klíčů gateway; každý
   strop potřebuje okno.
3. **Plný disk ClickHouse ztrácel spany tiše** (Collector „Dropping data“, bez restartu, bez alertu) – ledger FinOps je jen tak důvěryhodný,
   jak je zdravý jeho sklad; retence + E4d výše.

## P4-9 Rotace admina Postgresu

**Rozhodnutí:** heslo admina Flexible Serveru (`platform`) rotuje stejný postup jako ostatní tajemství (P4-7), jen krok „nová hodnota“ má dvě
strany: **server** (ARM `PATCH …/flexibleServers/<n>` `administratorLoginPassword` identitou GitHub Actions – Contributor na RG; hodnota jde
tělem requestu, ne argumentem procesu) a **Key Vault** (nová verze `pg-platform-password`). Pak ESO force-sync Secretů `postgres-auth`,
`agentgateway-secrets`, `zakazka-finops`, `dapr-components` a nové pody konzumentů: Keycloak (JDBC), gateway (sqlx), aplikace (FinOps/registr
DSN) s daprd (state store). Paměť a Governance MCP admina nepoužívají (RLS role, P4-8) a nerestartují se. Terraform heslo serveru ani verzi
v Key Vaultu po založení nepřepisuje (`ignore_changes`), `random_password.pg` slouží jen prvnímu apply. Selhání zápisu do Key Vaultu vrací
server na starou hodnotu (Secrety i pody ji mají), takže postup nikdy neskončí s heslem, které nikdo nezná.

| Varianta | Proč ne / proč ano |
|---|---|
| `terraform apply -replace=random_password.pg` (server + KV naráz) | konzistentní state, ale rotace = běh Terraformu s právy na celou infrastrukturu; workflow `infra` není nástroj operátora; hodnota projde state souborem |
| `az postgres flexible-server update --admin-password` | hodnota v argumentech procesu (ps, log runneru) – porušuje pravidlo platformy |
| **ARM PATCH + Key Vault + ESO + nové pody** (zvoleno) | stejný tvar jako P4-7, žádná stará hodnota, hodnota jen v těle requestu a v Key Vaultu; okno = restart tří konzumentů |
| Entra ID autentizace (passwordless, managed identity → token) | cílový tvar bez hesla; Keycloak JDBC a gateway sqlx token refresh neumí bez proxy/sidecaru – kandidát |
| služební role per konzument místo admina (keycloak, agentgateway, dapr, app) | least privilege, rotace per služba bez dopadu na ostatní; vyžaduje migraci vlastnictví schémat – kandidát |

Okno: mezi změnou hesla na serveru a Ready novými pody selhávají **nová** spojení konzumentů (pooly držených spojení běží dál); stejně jako
u DB rolí s restartem v P4-7 jde o minuty. Měření `--step p4-9` = p4-8 + **R3a–c** (rotace úplně na konci běhu, po ní harness staré heslo
nepoužije).

Výsledek měření: **98/98 PASS + 22 INFO** (`measure` run 42094889686, 2 běhy – běh 1 selhal před rotací na vypršelé assertion azure/login).
Nálezy (detail v README harnessu):

1. **Okno rotace admina 105 s** (ARM PATCH 11,5 s → KV → ESO 2,3 s → restart Keycloak/gateway/aplikace 60 s → konzumenti funkční za 24 s);
   staré heslo po rotaci odmítnuto, Keycloak vydává tokeny, Dapr state store čte, gateway bez chyb autentizace, FinOps bez chyb. Délku určuje
   start Keycloaku; paměť a Governance MCP bez přerušení.
2. **Identita GitHub Actions v dlouhém běhu**: assertion azure/login platí 5 min, az CLI pak nedostane token pro resource, který ještě nemá
   v cache (`AADSTS700024`); harness si obnoví přihlášení novým OIDC tokenem runneru (`az login --federated-token`) a opakuje volání –
   platí pro `measure` i `rotate`. Žádná role navíc: Contributor na RG stačí pro ARM PATCH hesla serveru.
3. Rollback serveru na starou hodnotu při selhání zápisu do Key Vaultu zůstává netestovaná větev (zápis uspěl).

## P4-10 Pojmenovaný tunnel + Cloudflare Access

**Rozhodnutí:** stálá adresa GUI = pojmenovaný (remotely-managed) Cloudflare Tunnel s published application `platforma.<doména>` →
`http://127.0.0.1:8011` a před ním **Cloudflare Access** (self-hosted aplikace na ten hostname). Dvě vrstvy přihlášení s různou rolí:
Access rozhoduje, **kdo se k hostname vůbec dostane** (e-mail OTP pro lidi, service token pro harness a operátora – policy *Service Auth*),
Keycloak rozhoduje, **kdo je v platformě** (tenant, role, mandát). Origin (veřejný listener aplikace) navíc **ověřuje Access JWT**
`Cf-Access-Jwt-Assertion` (RS256, klíče z `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs` podle `kid`, `aud` = AUD tag aplikace,
`iss` = team domain) – podle docs „requests which bypass Cloudflare Access (for example, due to a network misconfiguration) are rejected“.
Bez nasazení (Key Vault `cloudflare-*` = `quick`/`none`) běží dál quick tunnel bez Access jako dosud (měření, dev). Quick tunnel po nasazení
Access **nepoužívat** – náhodný hostname bez Access je veřejný.

| Varianta | Proč ne / proč ano |
|---|---|
| quick tunnel (P4-4) | bez účtu a domény, ale hostname náhodný per start podu, bez SLA a bez Access – jen měření/dev |
| pojmenovaný tunnel bez Access | stálá adresa, ale přihlášení chrání jen Keycloak + P4-5 (zámek, rate limit); kdokoli na internetu zkouší hesla |
| **pojmenovaný tunnel + Access + ověření JWT na originu** (zvoleno) | zdarma (Free plán, 50 uživatelů Zero Trust – neověřeno v docs limitů), OTP e-mailem bez IdP, service token pro automaty (50/účet), audit v Cloudflare i v ledgeru; origin odmítne vše, co nepřišlo přes Access |
| „Protect with Access“ na published application (cloudflared ověřuje JWT sám) | stejná ochrana bez kódu v aplikaci; zvoleno ověření v aplikaci kvůli auditu (`ACCESS_DENIED`, identita Access v `GUI_LOGIN`) – lze zapnout obojí |
| Ingress + cert-manager + veřejná IP | záloha z P4-4; platí se za LB/IP a chybí Access vrstva |

**Fakta (Cloudflare docs – zdrojové soubory `cloudflare/cloudflare-docs`, ověřeno 2026-11-06):**
- JWT: header `Cf-Access-Jwt-Assertion` (cookie `CF_Authorization` není zaručená), klíče na `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs`
  (`keys` JWK, rotace po 6 týdnech, starý klíč platí 7 dní – párovat podle `kid`, nekešovat natvrdo), `aud` = Application Audience (AUD) Tag
  (Zero Trust → Access controls → Applications → Edit → Additional settings), `iss` = team domain (`validating-json.mdx`).
- Identita v JWT: člověk `email`, `sub`; service token `common_name` = Client ID, `sub` prázdný (`application-token.mdx`).
- Service token: hlavičky `CF-Access-Client-Id` / `CF-Access-Client-Secret`, policy s akcí **Service Auth**; nové secrety od 2026-08-26 ve tvaru
  `cfast_…` (pro skenery); rotace API s `previous_client_secret_expires_at`; limit 50 tokenů/účet (`service-tokens.mdx`, `account-limits.mdx`).
- Published application vyžaduje **aktivní doménu (zónu) v účtu Cloudflare** (full nebo partial CNAME setup); zone apex nemůže být CNAME
  (`self-hosted-public-app.mdx`, `create-remote-tunnel.mdx`). Víceúrovňová subdoména vyžaduje Advanced Certificate → použít jednu úroveň
  (`platforma.<doména>`).
- Doporučení docs: Access aplikaci založit **před** published application, jinak je hostname do té doby veřejný.

Tok: člověk → `https://platforma.<doména>` → Access (OTP e-mail) → JWT v hlavičce → tunnel → sidecar → `127.0.0.1:8011` → middleware ověří JWT
(403 + `ACCESS_DENIED` bez platného) → GUI / AG-UI (Keycloak jako dosud; `GUI_LOGIN` nese `access.email_hash` / `service_token`). Harness: service
token ze Secretu `cloudflare-access` do hlaviček všech volání přes tunel i do kontextu prohlížeče (Playwright `extra_http_headers` – nese je i
fetch z GUI). Tajemství: Key Vault `cloudflare-tunnel-token/hostname` (P4-4) + `cloudflare-access-team-domain/aud/client-id/client-secret`
(Terraform výchozí `none`, `ignore_changes`) → ESO → Secrety `cloudflare-tunnel`, `cloudflare-access` → env sidecaru a aplikace.

### Postup ostrého nasazení (doména `autonomous.place`, 2026-11-06)

Cloudflare objekty zakládá workflow **`cloudflare`** (`tools/cloudflare/cf_setup.py`, idempotentní) a hodnoty zapíše identitou Actions
rovnou do Key Vaultu – nic tajného neprojde chatem, Gitem ani logem (jen identifikátory a AUD tag). Adam dělá jen to, co API neumí:

1. **Doména jako zóna** v účtu Cloudflare (hotovo: `autonomous.place` koupena přes Registrar = zóna `active`).
2. **Zero Trust onboarding** v dashboardu: Zero Trust → team name (např. `autonomous-place` → `https://autonomous-place.cloudflareaccess.com`),
   plán **Free**, platební údaje (docs `choose-team-name.mdx`: krok je nutný i u Free, nic se neúčtuje). Skript organizaci zkusí založit API,
   bez dokončeného onboardingu to ale může odmítnout → pak tento krok.
3. **API token** (My Profile → API Tokens → Create Token → Custom): Account *Cloudflare Tunnel: Edit*, *Access: Apps and Policies: Edit*,
   *Access: Service Tokens: Edit*, *Access: Organizations, Identity Providers, and Groups: Edit*; Zone *Zone: Read*, *DNS: Edit* – Zone Resources
   jen `autonomous.place` (v novém UI tokenů = druhá policy se scope zóny; bez zónových práv skript DNS přeskočí a vypíše CNAME k ručnímu
   naklikání). Token uložit jako secret prostředí **dev** `CLOUDFLARE_ZT_TOKEN` (repo → Settings → Environments → dev → Secrets);
   po nasazení ho lze smazat/revokovat (objekty už existují), pro rotaci service tokenu založit znovu.
4. **Actions → `cloudflare` → `setup`** (zone `autonomous.place`, host `platforma`, team `autonomous-place`, email = e-maily lidí pro OTP):
   zóna → organizace → IdP One-time PIN → service token `platforma-harness` (existující se rotuje) → Access aplikace `platform.autonomous.place`
   (policy *Service Auth* pro service token + *Allow* e-maily, session 24 h, bez App Launcheru) → tunnel `platforma` (remotely-managed, ingress
   `platform.autonomous.place` → `http://127.0.0.1:8011`, fallback 404) → DNS CNAME `platform` → `<tunnel>.cfargotunnel.com` (proxied) →
   Key Vault 6 hodnot. Hostname byl do 2026-11-24 `platforma.autonomous.place`; `setup` s novým `host` najde Access aplikaci podle jména
   a přepíše jí doménu (policy a AUD zůstávají), přepíše ingress tunelu a smaže starý CNAME – jména objektů v Cloudflare (`platforma`,
   `platforma-harness`) zůstávají. Když cluster běží, workflow vynutí ESO sync a nové pody aplikace; když neběží, hodnoty se načtou při startu
   (`measure` si to pojistí `cf_sync`: force-sync + nové pody, pokud pod běží ve starém režimu).
5. **Actions → `cluster` → `start`**, po 3 min **`status`**: Summary `https://platforma.autonomous.place/gui – Cloudflare Access (nejdřív e-mail OTP), pak …`
   a `vstup access=True`. V prohlížeči: Access stránka → e-mail → kód z mailu → Keycloak login jako dosud.
6. **Actions → `measure` → `e2e: p4-10`** → N3a/N3b PASS. `cloudflare` → `status` kdykoli ukáže stav objektů a shodu Key Vaultu (bez hodnot);
   `teardown` vrátí quick tunnel bez Access (smaže DNS, tunnel, aplikaci, service token, Key Vault `quick`/`none`; organizace a OTP zůstávají).

**Provedeno 2026-11-06** (vše z Actions, identitou workflow; v chatu jen identifikátory): `cloudflare status` 42256472261 (zóna `active`,
organizace `autonomous-place.cloudflareaccess.com` z onboardingu, nic dalšího) → `cloudflare setup` 42256617813 (IdP One-time PIN, service
token `platforma-harness` do 2027-11-06, Access aplikace `platforma.autonomous.place` s policy Service Auth + Allow pro e-mail Adama, tunnel
`platforma` + ingress, DNS CNAME, 6 hodnot v Key Vaultu; cluster stál) → `cluster start` 42256769898 → `measure p4-10` 42258369131
(cf_sync: pody už v režimu named+access, `stale: False`; **N3a/N3b PASS**, 99/1 – nález L2b níže) → oprava → `images` 42286347613 →
`measure p4-10` 42289070940. Token `CLOUDFLARE_ZT_TOKEN` v prostředí `dev` lze po nasazení smazat (objekty existují); pro rotaci service tokenu
(`cloudflare setup` znovu) založit nový s týmiž právy.

Ruční varianta (dashboard místo workflow) zůstává možná: stejné objekty, hodnoty do Key Vaultu přes portál jako *New version* – nikdy do Gitu ani do chatu.

Měření `--step p4-10` = p4-9 + **N3a–c**: N3a zvenčí (hostname ze Secretu, sidecar připojený tokenem, bez service tokenu zastaví edge 302/403,
s ním GUI 200 / AG-UI 401 / `/health` `access=True`, `GUI_LOGIN` s identitou Access), N3b zevnitř podu (origin bez JWT i s podvrženým 403,
`ACCESS_DENIED` s důvodem a hashem IP), N3c INFO (spojení sidecaru, čas). Bez nasazení N3a–b **SKIP**.

Výsledek měření: **100 PASS / 0 FAIL / 23 INFO / 0 SKIP** (`measure` run 42289070940, ostrý tunnel + Access; předtím run 42194513070 bez Access
98/0/23/2 SKIP a run 42258369131 ostrý 99/1 – nález 2). Nálezy (detail v README harnessu):

1. **Access funguje tak, jak docs slibují, a origin ho ověřuje proti skutečným klíčům Cloudflare**: bez service tokenu edge vrací 302 na
   `autonomous-place.cloudflareaccess.com` (origin nic nevidí), se service tokenem GUI 200 / AG-UI 401 (Keycloak dál) / `/health` `access=True`;
   16× `GUI_LOGIN` s identitou service tokenu; zevnitř podu bez JWT i s podvrženým JWT 403 a `ACCESS_DENIED` (`missing_jwt`, `DecodeError`)
   s hashem IP. Sidecar drží 4 spojení pojmenovaného tunelu (quick tunnel 1), žádný `*.trycloudflare.com` v logu.
2. **Re-registrace klíčů gateway po úklidu měla okno 401** (L2b, run 42258369131): sonda týmž klíčem dostala 200 hned (`propagation_s 0`)
   ze **staré** konfigurace repliky (klíče ještě neodebrané – kubelet sync ConfigMapy ~40–90 s), pak replika načetla verzi bez klíčů a role
   architekt dostala 401 (`invalid credentials`), než dorazila verze s re-registrací. Oprava: re-registrace zapíše spolu s klíči rolí
   **hlídací klíč s novou hodnotou**, sonduje jím všechny repliky (200 = replika načetla verzi s re-registrací) a pak ho z ConfigMapy odebere;
   L2b vyžaduje `probe: sentinel`. Totéž okno měl produkční GC (resume zakázky do ~90 s po úklidu) – oprava platí i pro něj.
3. Terraform: `for_each` nesmí být odvozeno ze `sensitive` proměnné (apply 42180362186 selhal na validaci) – klíče secretů jsou pevné,
   hodnoty `lookup(...)`; apply 42194305253 založil `cloudflare-access-{team-domain,aud,client-id,client-secret}` = `none`.
4. `cf_sync` nebyl v ostrém běhu potřeba (`stale: False`): cluster při `setup` stál, pody vznikly už s hodnotami z Key Vaultu; pojistka
   zůstává pro `setup`/`teardown` za běhu clusteru.

## P4-11 Úkoly z plánu ADR a smyčka Review → Implementace

**Rozhodnutí (2026-11-20, po eval scénářích 1–2):** orchestrátor dosud uměl jeden úkol a review bez důsledku (verdikt jen do ledgeru →
H4). Procesy P3/P4 ([procesy.md](../organization/procesy.md)) ale předpokládají plán úkolů z ADR a smyčku Review → Implementace ≤ 2;
eval scénář 2 ukázal Reviewera s `ok` nad odchylkou od zadání a scénář 3 vyžaduje více úkolů. Zvoleno:

| Prvek | Jak |
|---|---|
| Plán úkolů | Architekt zapíše vedle `artifacts/adr.md` i `artifacts/ukoly.json` (`[{n, nazev, popis, soubory}]`, 1–`P0_MAX_TASKS`=4); chybí-li / neplatný → 1 úkol = poptávka (ledger `HANDOFF.plan`) |
| Implementace | Vývojář běží **per úkol** (prompt: úkol n/N, soubory předchozích úkolů v cwd), stejná větev a jeden PR |
| Review | Reviewer **per úkol a kolo** (`P0_REVIEW_ROUNDS`=2), předchozí review odloženo jako `review-<úkol>.<kolo>.md`; `changes_requested` → `REVIEW_LOOP` → Vývojář opraví podle textu review → další kolo; po posledním kole `REVIEW_UNRESOLVED` (nezastaví – rozhodne člověk v H4, karta ukazuje verdikt) |
| Publikace | PR až po review všech úkolů, jednou (H4 jednou); tělo PR nese úkoly a poslední verdikt |
| Chyby | každý běh role dál přes bod `role` (P4-10 nálezy) |

| Varianta | Proč ne / proč ano |
|---|---|
| PR per úkol (procesy.md doslova) | N× H4 pro člověka, N větví; u 1–4 úkolů zakázky zbytečná režie – jeden PR, review per úkol uvnitř |
| review po publikaci (jako dosud) s aktualizací PR | další zápisy do GitHubu při každé opravě; review nad pracovním adresářem je levnější a PR vzniká až z přijatého stavu |
| **review před publikací, smyčka ≤ 2, PR jednou** (zvoleno) | odpovídá procesu, minimum HITL, nevyřešený verdikt je viditelné rozhodnutí člověka |

Měření `--step p4-11` = p4-10 + **V2a–c** (zakázka z API s markery `[TEST-PLAN]`/`[TEST-LOOP]` – mock Architekt zapíše 2 úkoly, mock Reviewer dá
v 1. kole úkolu 1 `changes_requested`): V2a úkoly z plánu (TASK_START 1/2, 2/2; Vývojář 3 běhy bez chyby), V2b smyčka (verdikty
`changes_requested` → `ok` → `ok`, jeden REVIEW_LOOP, PR jednou, H4), V2c čas.

Výsledek měření: **101 PASS / 0 FAIL / 24 INFO / 1 SKIP** (run 44797987864, 2026-11-20; 1. běh 44777262164 101/1 – jediný FAIL L1c, viz nález).
V2a: `plan: ok:2`, TASK_START 1/2 a 2/2, Vývojář 3 běhy (úkol 1 kolo 1, úkol 1 kolo 2 po review, úkol 2) bez chyby; V2b: verdikty
`changes_requested` → `ok` → `ok`, jeden `REVIEW_LOOP`, `unresolved: 0`, PR jednou (mock GitHub), H4 otevřen; V2c 422 s, 7 běhů rolí.

Nález měření: kontrola L1c (P4-2/P4-3, zakázka „ostrý běh“ bez ostrých tajemství → 401 → bod `publikace`) předpokládá výchozí mock hodnoty
v Key Vaultu. Po eval scénářích tam jsou ostré hodnoty → zakázka L1c proběhla naostro (Account s živým modelem, issue nosiče H1 na skutečný
GitHub #60). Od 2e6d1e6 harness L1c **přeskočí** (SKIP), když preflight `/_live/model` nebo `/_live/github` vrátí 200 – měření s ostrými
tajemstvími tak neplatí tokeny ani nezakládá issue; ostrý běh patří jen do `p4-2-live` a eval scénářů. Kvalitu plánu a review živého modelu
změří eval scénář 3 ([eval-scenare.md](../organization/eval-scenare.md)).

## P4-12 Repozitář per tenant a nasazení zakázky do Azure po H5

### P4-12a Repozitář per tenant (soukromé repo zákazníka)

**Rozhodnutí (návrh 2026-12-04, Pozn. Adam):** `akczcz/adam` je veřejný; zakázka zákazníka (zadání, ADR, kód, issue a PR s jeho jménem) tam nepatří. Cílový repozitář je dnes napevno na třech místech: `P0_GITHUB_REPO` aplikace (`app.py`, výchozí `akczcz/adam`),
autorizace routy `github-api` v rolegen (`render_k8s.py` `GITHUB_REPO`, CEL jen `/repos/akczcz/adam/`) a rozsah fine-grained PAT
(`secrets.tf`: „repo platformy“). Zvoleno **repozitář per tenant**:

| Prvek | Jak |
|---|---|
| Zdroj pravdy | `knowledge/organization/tenants.yaml`: tenant `demo` (`name: Holdingový zákazník – demo 2026-12-11`, `profile: standard`, `budget_usd: 30`, `role_pods: true`, `humans: [adam]`) s novým polem **`github_repo: akczcz/demo-ai-inventura`** (soukromé, založí Adam ručně, prázdné s README); tenanti bez pole = repo platformy (acme dogfooding) |
| Gateway | rolegen generuje autorizaci routy `github-api` jako **sjednocení** repozitářů z `tenants.yaml` + repo platformy (preflight, workflow dispatch); každý repo cesta `/repos/<owner>/<repo>/` GET/POST/PATCH/PUT – stejná CEL, víc větví |
| Aplikace | `_publish` a preflight berou repo z tenanta zakázky (`org.tenants.github_repo`, naplní rolegen/`tenants.yaml` při startu); `P0_GITHUB_REPO` zůstává jen jako výchozí; `P0_MERGE_TARGET` (materializace do stromu platformy) jen pro tenant platformy |
| PAT | jeden fine-grained PAT s výběrem obou repozitářů (`adam`: contents, issues, pull_requests, **actions write** pro P4-12b; `demo-ai-inventura`: contents, issues, pull_requests); hodnota dál jen v Key Vaultu → ESO → gateway |
| Viditelnost | repo private = vidí jen `akczcz`; po meetingu lze pozvat lidi zákazníka jako čtenáře (GitHub collaborator), nebo repo smazat; disclosure čl. 50 na issue/PR zůstává |
| Měření | N5a preflight `GET /repos/akczcz/demo-ai-inventura` přes gateway 200/401 (zapojení), N5b zakázka tenanta `demo` publikuje issue/PR do repa tenanta a zakázka tenanta `acme` dál do repa platformy (mock GitHub per repo), N5c cesta mimo seznam repozitářů → gateway 403 |

Zjednodušení: `tenants.yaml` je v tomto repu veřejné – název repa zákazníka tam bude vidět (ne obsah); pokud vadí, tenant `demo` jde
přidat až v soukromém overlay (kandidát: `tenants.yaml` per prostředí). Tenant i repo po demu smazat (`cluster stop-zakazky`, GC klíčů).

### P4-12b Nasazení po H5

**Rozhodnutí (návrh 2026-12-04, Pozn. Adam):** eval scénář 6 ([eval-scenare.md](../organization/eval-scenare.md)) má publiku u holdingového zákazníka
ukázat řetězec poptávka → firma → **aplikace běžící v Azure** → účet. Dnes H5 „nasazení“ = PDP rozhodne `deploy`, executor zapíše `EXECUTED`
a nic nenasadí (`app.py` executor umí jen `merge`; procesy.md P5 „Dogfooding: deploy = merge do main“). Role SRE existuje (`roles/sre.yaml`),
ale je `unevaluated` (P2-5 gate) a nemá deploy MCP server – plná P5 (runbook, předávací protokol, deploy-executor s token exchange T13) je
mimo rozsah týdne. Zvoleno **v0 bez role SRE**: nasazení jako deterministická aktivita executoru přes CI, stejně jako merge.

| Varianta | Pro | Proti | Verdikt |
|---|---|---|---|
| **A** executor po H5 → `workflow_dispatch` GitHub Actions `deploy-zakazka` → `az acr build` + `az containerapp up` (OIDC identita Actions) | vše existující: routa `github.platform.internal` + PAT v gateway (POST pod `/repos/akczcz/adam/` je povolen), OIDC federace prostředí `dev`, ACR; krátkodobý credential vydaný až po H5 = tvar T13; žádné tajemství v podu ani v aplikaci | PAT potřebuje navíc oprávnění `actions: write`; stav nasazení se musí dotázat zpět (poll runu) | **zvoleno** |
| B deploy MCP server (Helm/ACA) + role SRE s evaly | odpovídá procesy.md P5 a `roles/sre.yaml` | nový MCP server, evaly role, egress routa na ARM s `backendAuth`, token exchange – dny práce, bez měření do 2026-12-11 | později (P4 kandidát „P5 naostro“) |
| C CI nasadí automaticky při merge do `main` (push trigger) | nejmenší změna | nasazení předchází H5 → N2 bez schválení člověka; H5 by byl formalita po faktu | ne (porušuje autonomie.md N2) |
| D nasazení do AKS platformy přes Flux (manifest do `infra/`) | žádný další Azure zdroj | zakázka zákazníka v clusteru platformy (hranice tenantů), Flux reconcile mimo workflow, veřejný vstup jen přes tunnel | ne |

Návrh mechanismu (A):

| Prvek | Jak |
|---|---|
| Spouštěč | `executor(action=deploy)` po H5: PDP allow → `_publish(z, "deploy", …)` = `POST /repos/akczcz/adam/actions/workflows/deploy-zakazka.yml/dispatches` (vždy repo platformy – tam žije workflow) s `inputs: {repo: <repo tenanta>, zakazka, sha, app_path}` (`ref: main`, merge SHA z H4); ledger `DEPLOY_DISPATCHED` |
| Workflow `deploy-zakazka` | běží v `akczcz/adam` (OIDC federace `environment:dev` existuje jen pro repo platformy); vstup `repo` + `sha` + `zakazka`; soukromé repo tenanta stáhne PAT z Key Vaultu (identita Actions ho čte už v `measure`), nikdy přes Actions secret; `az acr build` z `zakazky/<id>/` (Dockerfile z úkolu Vývojáře; tag = merge SHA), `az containerapp up` do prostředí `cae-platform-dev` (consumption, external ingress, port 8080, `--min-replicas 0`), název `zak-<id-lower>`; summary + komentář na issue zakázky s URL (disclosure `generated_by: platform`) |
| Stav zpět | aplikace polluje `GET …/actions/runs?event=workflow_dispatch` (GET povolen) do `conclusion`; `success` → `GET <url>/health` 200 → ledger `DEPLOYED url= image= run=` → registr `org.zakazky.deploy_url`; `failure`/timeout 15 min → bod **`nasazeni`** (opakovat / pozastavit; SLA 4 h → vlastník Nasazení, jako `publikace` P4-3) |
| GUI | karta zakázky `Dokonceno`: odkaz na aplikaci + run; FinOps: řádek „nasazení“ s odhadem ceny z ceníku ACA (mimo ledger gateway; skutečná cena až z Azure Cost Management – označit jako odhad) |
| Rollback / úklid | reverzibilní alternativa N2 v0 = `az containerapp revision` předchozí revize (workflow `cluster` akce `deploy-rollback`), úklid `deploy-cleanup <id>` po demu; ACA prostředí vzniká Terraformem (`infra/terraform`, consumption, bez VNet – POC bez dat) |
| Hranice | nasazená aplikace je **veřejná bez autentizace** (demo bez dat); scénář 6 to vyžaduje – pro ostrý provoz by vstup šel přes Cloudflare Access nebo ACA built-in auth (Entra); Dockerfile Vývojáře běží jako non-root, obraz z ACR, bez tajemství |
| Orchestrátor | změna `zakazka_wf.py` (nová verze, Dapr named versioning E6): H5 → `executor(deploy)` → `wait_deploy` (poll aktivita) → `nasazeni` bod; starší instance běží na své verzi |

**Stav implementace 2026-12-04 (změřeno `p4-12` – výsledek níže):**

| Část | Co je v kódu |
|---|---|
| P4-12a | `tenants.yaml`: pole `github_repo` (acme = `akczcz/adam`, nový tenant `demo` = `akczcz/demo-ai-inventura`, člověk `demo`); rolegen nese `github_repo` v `tenants.json` a OPA datech, `render_k8s.py` generuje autorizaci routy `github-api` jako sjednocení repozitářů (+ z Actions API jen `deploy-zakazka.yml/dispatches`, jeho `runs` a GET `runs/<id>`); `app.py` `repo_of(z)` (issue/PR/merge do repa tenanta), preflight `/_live/github?tenant=demo`; `org.tenants.github_repo`; mock GitHub eviduje repo u issue/PR; Keycloak uživatel `demo` (realm JSON, Secret `keycloak-humans`, ESO, Terraform `kc-user-demo-password`); harness Q1/R1 počítají s pěti lidmi |
| P4-12b | `app.py`: executor `deploy` → `deploy_dispatch` (jen artefakt s `Dockerfile` v kořeni zakázky, jinak `DEPLOY_SKIPPED` a Dokonceno jako dřív) → `_publish(kind="deploy")` = `workflow_dispatch` `deploy-zakazka.yml@main` v repu platformy (vstupy repo tenanta, zakázka, sha merge z merge-executoru, `zakazky/<id>`, číslo issue, tenant); aktivita `deploy_status` (jeden dotaz: běh podle `run-name: deploy <id>`, výsledek z komentáře issue `DEPLOYED url=… image=… run=…` / `DEPLOY_FAILED …`); `zakazka_wf.py` (nová verze `140428cb51c2`): H5 → executor → `wait_deploy` (timer `deploy_poll_s`, strop `deploy_timeout_s`, env `P0_DEPLOY_*`) → úspěch = Dokonceno s `deploy_url`/`deploy_run` (výstup, `org.zakazky.deploy_url`, AG-UI stav, dlaždice „nasazeno“ v GUI), selhání/timeout = bod **`nasazeni`** (`deploy.retry`; schválení = executor znovu s tokenem H5, zamítnutí/timeout = Pozastaveno); `.github/workflows/deploy-zakazka.yml` (OIDC environment dev, PAT z Key Vaultu jen pro checkout repa tenanta a komentář, `az acr build`, `az containerapp create/update` s identitou AcrPull, health check `/health`, `concurrency` per zakázka, validace vstupů); Terraform `aca.tf` (Log Analytics, `cae-platform-dev`, identita `id-zakazky-deploy-<suffix>` + AcrPull); `cluster.yml` akce `deploy-status`, `deploy-cleanup`, `deploy-rollback`; mock GitHub Actions (`dispatches`, `runs`, komentář; `FAILDEPLOY` v id = první běh failure); harness `n4_flow` (N5a–c, N4a–c), `measure.yml` volba `p4-12` |

Prerekvizity (Adam ručně, mimo Git): soukromé repo `akczcz/demo-ai-inventura` (prázdné s README; GitHub App platformy repozitáře zakládat
nesmí – 403 `Resource not accessible by integration`, 2026-12-04); fine-grained PAT v Key Vaultu (`github-token`, nová verze) pro obě repa
(`adam`: Contents, Issues, Pull requests, **Actions** RW; `demo-ai-inventura`: Contents, Issues, Pull requests RW) + `cluster.yml live-sync`; registrace
providerů `Microsoft.App` a `Microsoft.OperationalInsights` v předplatném (identita Actions je jen Contributor na RG, `azure-oidc.sh` je má
v seznamu); po merge **nejdřív `infra.yml`** (Terraform: ACA prostředí, identita, secret `kc-user-demo-password`) a teprve pak Flux/ESO –
jinak ExternalSecret `keycloak-humans` nenajde klíč `demo` a Secret se neobnoví.
**Stav prerekvizit 2026-12-04:** vše hotovo – repo založeno (Adam), PAT v Key Vaultu (nová verze `github-token`), providery zaregistrovány,
`infra.yml` apply prošel (po třech opravách, viz výsledek měření), `live-sync` → preflight `github ok=True` i `github?tenant=demo ok=True`.

Varianta pro později: workflow přímo v repu tenanta s vlastní federovanou identitou (`azure-oidc.sh` přidá subjekt repa) – zákazník pak
nasazení vlastní; v0 ne (další identita a Terraform před demem).

Měření `--step p4-12` = p4-11 + **N5a–c** (repo per tenant) + **N4a–c** nad mock GitHubem (`mock_github.py` dostane `dispatches` a `runs`): N4a po H5 ledger
`DEPLOY_DISPATCHED` s run id a `ref: main`; N4b mock run `success` → `DEPLOYED` s URL, karta zakázky ukazuje odkaz, `org.zakazky.deploy_url`;
N4c mock run `failure` → bod `nasazeni` v GUI (opakovat → `DEPLOYED`; pozastavit → `Pozastaveno`), PDP bez approval tokenu → `EXECUTOR_REFUSED`.
Ostré nasazení do ACA změří až eval scénář 6 (N4d ručně: URL 200, obraz v ACR s tagem merge SHA, komentář na issue).

**Výsledek měření 2026-12-04 (run 47247027958, `measure e2e=p4-12`, s1=false, stop=true):** `{'PASS': 107, 'FAIL': 0, 'INFO': 25, 'SKIP': 1}`
(SKIP = L1c ostrá zakázka z GUI, protože Key Vault drží ostré klíče – záměrně se neplatí). Krok e2e 1 h 56 min, N4/N5 547 s (zakázky `P31-020445-n4`,
`P31-020445-FAILDEPLOY`); cluster po měření zastaven (AKS + PG).

| Kontrola | Výsledek |
|---|---|
| N5a repo per tenant | issue, PR i merge zakázky tenanta `demo` v `akczcz/demo-ai-inventura`, dispatch nasazení v `akczcz/adam`; ledger `PUBLISHED` nese repo |
| N5b konfigurace z Gitu | `tenants.json` `github_repo` (acme = repo platformy, demo = repo zákazníka, beta/platform bez), gateway povoluje jen sjednocení obou repozitářů (`akczcz/jiny-repo` ne), `org.tenants.github_repo` synchronizováno |
| N5c preflight repa tenanta | `GET /repos/akczcz/demo-ai-inventura` přes gateway s PAT z Key Vaultu → 200 (ostrý PAT pokrývá soukromé repo zákazníka) |
| N4a dispatch po H5 | `workflow_dispatch deploy-zakazka.yml@main` se vstupy repo tenanta, merge SHA, `zakazky/<id>`, číslo issue, tenant; jen s `Dockerfile`; aplikace bez cloudového práva |
| N4b výsledek nasazení | timer `deploy_status` → run `success` → z komentáře issue `DEPLOYED url= image= run=` → ledger, výstup `deploy_url`/`deploy_run`, `org.zakazky.deploy_url`, dlaždice „nasazeno“ v GUI; Dokonceno |
| N4c selhání nasazení | první dispatch `failure` → `DEPLOY_FAILED` + NOTIFY → bod `nasazeni` (karta s chybou a odkazem na běh) → schválení `deploy.retry` (org.approvals) → druhý dispatch `success` → Dokonceno s URL |

Nálezy z cesty k měření (provoz, ne kód zakázky):

| Nález | Co se stalo | Řešení |
|---|---|---|
| GitHub nedoručil push event | po merge PR #82 (00:54 UTC) vznikl jen `PullRequestEvent merged`, `PushEvent` na `main` přišel až v 01:04 → `infra.yml`/`images.yml` se spustily s 10 min zpožděním; API mezitím vracelo 502 | ručně `workflow_dispatch`; běhy sdílejí concurrency `terraform-platform-dev`, takže se nepřebily |
| `terraform fmt -check` | komentáře za `output` bloky zarovnány jinak než `fmt` | komentář na vlastní řádek (PR #83); `fmt` před commitem |
| azurerm 5: ACA prostředí | `log_analytics_workspace_id` vyžaduje `logs_destination = "log-analytics"` | doplněno (PR #84) |
| Key Vault `content_type` ≤ 255 znaků | popis PAT měl 256 → `BadParameter`; apply vytvořil novou verzi tajemství, hodnota (ostrý PAT) zůstala – preflight 200 | zkráceno (PR #84) |
| pool `kata` při zastaveném clusteru | Azure doplňuje `upgrade_settings` (max_surge 10 %), Terraform ho chtěl odebrat → `OperationNotAllowed` | `ignore_changes = [node_count, upgrade_settings]` (PR #84); apply tak nevyžaduje běžící cluster |
| předletová kontrola | `status`/`live-sync` ověřovaly PAT jen pro repo platformy | přidáno `github?tenant=demo` (PR #84) |

Časový plán k demu 2026-12-11: ~~P4-12a + P4-12b kód + mock měření do 2026-12-05, repo + Terraform ACA + PAT 2026-12-08~~ **hotovo 2026-12-04**; ostrý běh scénáře 6 2026-12-08/09 (nebo dříve na Adamův pokyn),
záznam `promo` 2026-12-10. Pokud N4 nebo ACA neprojde, demo běží bez nasazení (scénář jako 1–5: PR a GUI) – rozhodnout nejpozději 2026-12-09.

## Rizika

| Riziko | Řešení |
|---|---|
| PAT v gateway smí víc než zakázka potřebuje | fine-grained PAT jen na repozitář platformy + autorizace routy gateway (cesta `/repos/akczcz/adam/`, metody GET/POST/PATCH/PUT) + ruleset `main`; revokace po běhu |
| Živý model = útrata; alias `live-*` může použít kdokoli s klíčem role | klíče role × zakázka mají rozpočty (Block 24h/30d), strop zakázky (`zakazka-30d-block`), ledger gateway per request → FinOps; klíč modelu s limitem workspace |
| Neznámý alias modelu (překlep, dvojí prefix) spadne do catch-all `*` = mock a zakázka „live“ běží tiše na mocku | `AGENT_RUN.model` v ledgeru + check L1c/V1c; ~~catch-all odstranit~~ **P4-3**: konfigurace bez `*`, neznámý alias → 404 (L2a) |
| Veřejná URL GUI (quick tunnel) bez Access: kdokoli s adresou může zkoušet přihlášení | hostname náhodný per start podu a jen po dobu měření; veřejný listener nese jen GUI + AG-UI (interní API ne); ~~brute-force detection kandidát~~ **P4-5**: zámek účtu po 5 selháních, 20 loginů/min/IP, audit s hashem IP, idle odhlášení; ~~pro stálý provoz pojmenovaný tunnel + Access (P4-4 postup)~~ **P4-10**: pojmenovaný tunnel + Access (OTP e-mail / service token) + ověření JWT na originu, nasazeno na `platforma.autonomous.place` (N3a/N3b PASS) |
| Origin za tunelem důvěřuje všemu, co přijde (obejití Cloudflare chybnou konfigurací sítě) | **P4-10**: middleware odmítne požadavek bez platného Access JWT (403, `ACCESS_DENIED`); `/health` bez dat zůstává otevřený |
| Dev hesla lidí harnessu (`adam/adam`, `bea/bea`, `platform-admin/…`) v realmu z Gitu na veřejné URL | ~~jen po dobu měření na náhodném hostname; hesla do Key Vaultu – kandidát~~ **P4-6**: hesla z Key Vaultu (ESO `keycloak-humans`), realm z Gitu jen s placeholdery, harness čte hesla ze Secretu |
| Závislost na Cloudflare (výpadek edge, změna podmínek Free plánu) | Ingress s veřejnou IP jako záložní varianta (rozhodnutí P4-4); aplikace uvnitř clusteru běží dál, tunnel bez readiness proby nic neshodí |
| Selhání publikace na GitHub (výpadek, vypršelý PAT, 422) v ostrém běhu | ~~instance FAILED bez eskalace~~ **P4-3**: rozhodovací bod `publikace` (opakovat / pozastavit), ledger `PUBLISH_FAILED`, SLA 4 h → eskalace provozu |
| Předletová kontrola `/_live/model` je placená (1 token) | jen na vyžádání v `p4-2-live` a v L1a (s výchozím klíčem 401, nic se neplatí) |
| Mandát obnoví jiný člověk tenanta než schvalovatel → role jedná jeho jménem | ledger `MANDAT renewed by`, GUI ukazuje držitele; kdo klikne, přebírá odpovědnost (T1) – stejné jako schválení |
| Keepalive = GUI otevřené v zapomenuté záložce drží mandát „navždy“ | jen dokud žije refresh token GUI (Keycloak SSO session); prodlužuje jen živý mandát držitele; ~~zapsat do GUI timeout session (kandidát)~~ **P4-5**: idle odhlášení 30 min, keepalive jen při aktivitě posledních 10 min |
| PAT v gateway dostane `actions: write` (P4-12) – spuštění libovolného workflow repa | autorizace routy gateway jen na `…/actions/workflows/deploy-zakazka.yml/dispatches` (+ GET runs); workflow sám přijme jen `zakazky/<id>/` a `ref: main`; dispatch jen z executoru s approval tokenem H5 |
| Nasazená POC aplikace je veřejná bez autentizace (P4-12, scénář 6) | bez reálných dat, `--min-replicas 0`, smazat po demu (`deploy-cleanup`); pro ostrý provoz Access / ACA auth |
| Tokeny v souboru aplikace | krátkodobé (30 min), 0600, tytéž tokeny jsou v historii workflow v Postgresu; úklid po 30 dnech |

## Changelog
- 2026-12-07 (večer): opravy nálezů 24 a 26 **ověřeny naostro** (`measure e2e=s6-fix` 30/0/4/0, run 47927643242): `pause-running` uprostřed běhu role → SUSPENDED → Resume → role znovu; schválení hned po Resume prošlo. Nález 25 naostro neověřitelný (mock bez prázdného repa). Obraz aplikace s opravami postaven (`images.yml` 47909176162) a nasazen restartem podů v harnessu; `cluster.yml stop` poprvé s `pause-running` – pozastavil i 169 stale zakázek harnessu (kandidát: úklid testovacích zakázek).
- 2026-12-07: opravy nálezů scénáře 6 před demem – `cluster.yml stop` pozastaví běžící zakázky (`/_admin/pause-running`) a výjimka aktivity role končí bodem `role`, ne FAILED (24); publikace PR inicializuje prázdné repo tenanta, preflight hlásí `main` (25); orchestrátor `bb191a2ee0a3` drží jednu úlohu události přes timeouty bodu (durabletask FIFO – nález 26). Nasadit obraz aplikace (`images.yml`) před dalším ostrým během.
- 2026-12-04 (odpoledne): **P4-12 ostře ověřeno** eval scénářem 6 – zakázka S6-12040955 tenanta `demo` publikovala jen do soukromého repa, po H5 workflow `deploy-zakazka` postavil obraz v ACR a nasadil Azure Container Apps (`DEPLOYED` URL, `/health` 200, merge → URL 3 min). Nálezy pro P4-12: prázdné repo tenanta → publikace PR 409 (preflight/inicializace), `az acr show-tags` z runneru bez AcrPull, první schválení po Resume ztraceno (orchestrátor), zastavení clusteru uprostřed role = FAILED; detail v eval-scenare.md (nálezy 24–29). Container App po demu smazat (`deploy-cleanup`).
- 2026-12-04 (noc): **P4-12 změřeno** – `measure e2e=p4-12` 107/0/25/1 (N5a–c repo per tenant, N4a–c nasazení po H5 nad mock GitHub Actions, run 47247027958); Terraform ACA nasazen (`cae-platform-dev`, identita AcrPull, Log Analytics, `kc-user-demo-password`), PAT pro obě repa ověřen přes gateway (200). Cesta: GitHub doručil push event po merge s 10 min zpožděním (ruční dispatch), tři opravy Terraformu (`fmt`, `logs_destination`, `content_type` ≤ 255, `ignore_changes upgrade_settings` poolu kata – PR #83, #84). Ostré nasazení do ACA zatím neběželo (scénář 6).
- 2026-12-04 (večer): **P4-12 implementováno, neměřeno** – repozitář per tenant (`tenants.yaml` `github_repo`, tenant `demo`, sjednocená autorizace routy gateway, `repo_of` v aplikaci) a nasazení po H5 (executor → `workflow_dispatch` `deploy-zakazka.yml` → ACR + Azure Container Apps, `deploy_status` timerem, bod `nasazeni`, `deploy_url` v registru/GUI); nová verze orchestrátoru `140428cb51c2`; harness `--step p4-12` (N5a–c, N4a–c nad mock GitHub Actions). Měření čeká na merge, `infra.yml` a cluster.
- 2026-12-04: **P4-12 návrh** – (a) repozitář per tenant: zakázka zákazníka do soukromého repa z `tenants.yaml` (`github_repo`), ne do veřejného `akczcz/adam`; (b) nasazení zakázky do Azure Container Apps po H5 přes GitHub Actions `deploy-zakazka` spuštěný executorem (varianta A), stav zpět pollem runu, selhání = bod `nasazeni`; předpoklad eval scénáře 6 (demo pro holdingového zákazníka 2026-12-11). Nic nenasazeno, neměřeno.
- 2026-11-24: hostname GUI přejmenován `platforma.autonomous.place` → **`platform.autonomous.place`** (jednotná angličtina): `cloudflare setup` s `host: platform` (nový výchozí) přepíše doménu Access aplikace (nalezena podle jména, policy a AUD zůstávají), ingress tunelu a Key Vault `cloudflare-tunnel-hostname`, starý CNAME smaže; pody aplikace vezmou nový `TUNNEL_HOSTNAME` při příštím startu clusteru (ověření: `cluster status` → adresa, OTP login, `measure` N3a). **Provedeno 2026-11-24:** první `cloudflare setup` (run 45408466939) skončil na `GET /accounts: 9109 Invalid access token` (secret `CLOUDFLARE_ZT_TOKEN` byl po P4-10 revokovaný, nic se nezměnilo) → Adam vložil nový token → `setup` 45409960255: aplikace `renamed_from platforma.autonomous.place` (policy Service Auth + Allow zachovány, AUD stejný), service token rotován (do 2027-11-06), ingress tunelu `platform.autonomous.place`, DNS CNAME `platform` založen a `platforma` smazán, 6 hodnot v Key Vaultu; `status` 45410204333 potvrdil shodu Key Vaultu (`hostname`, `aud`, `team_domain` = true). Cluster stál, pody si nový hostname a rotovaný service token vezmou při příštím startu (`measure` si to pojistí `cf_sync`); živé ověření (OTP login, N3a) při dalším startu.
- 2026-11-23: eval scénář 5, 1. běh (Z-11231600): nález 23 – timeout rozhodovacího bodu (H1a/H1/H2/H4/H5, dialog, klasifikace, rozpocet, role, publikace) dřív ukončil workflow (`COMPLETED` = `Pozastaveno`, Resume nemožný, práce ztracená); teď timeout = **pauza** stejnou cestou jako Stop (`pause_timeout`: `SUSPENDED`, `STOP by=timeout`, registr `Pozastaveno`) a po Resume se bod vystaví znovu – nová verze orchestrátoru `3c55dfff17a9`, harness P26c/B4 upraveny. Nálezy 21–22: stanovisko H1a jde rolím, Account má opravný běh bez `zadani.md` ([eval-scenare.md](../organization/eval-scenare.md)). 2. běh (Z-11232007) `Dokonceno` 0,177 USD – scénáře 1–5 hotové.
- 2026-11-23: eval scénář 4 ostře `Dokonceno` ve 2 bězích (Z-11231015 stop/resume 0,955 USD; Z-11231246 navýšení rozpočtu 1,226 USD) – nálezy 17, 18, 20 opraveny ([eval-scenare.md](../organization/eval-scenare.md)): Resume zakázky z její karty (AG-UI `action=resume`), stop/resume tenanta jen nad živými zakázkami (dřív prošel stovky zakázek harnessu, GUI bez odezvy, a obnovil 48 starých), mazání v podu role se propíše do `work/` (`FILES_REMOVED`); workflow `cluster` nová akce `stop-zakazky` a širší `diag`. Nález 19 (sonda propagace klíčů účtuje zakázce) a kandidáti (strop klíče = zbývající rozpočet) zapsány. Measure p4-11 běh 4: 100/1 – jediný FAIL N3a falešný (otevřená záložka GUI operátora = Access identita e-mail vedle service tokenu), kontrola opravena.
- 2026-11-22: eval scénář 3 ostře `Dokonceno` (Z-11221144, 3. pokus, 1,60 USD) – nálezy 8–16 opraveny ([eval-scenare.md](../organization/eval-scenare.md)): Account se ptá (`otazky.md`), rozhodnutí člověka z H1/H2 jde rolím, Reviewer čte soubory PR v podu (`work/` = `P0_WORK_DIR`), verdikt z prvního řádku review, soubory zakázek na PVC `zakazka-data` (restart aplikace je mazal), `P0_MAX_TURNS` 40, výstup nástrojů rolí se krátí jen se značkou, ne-UTF-8 soubory do PR jako base64; `cluster diag` kreslí osu zakázky a plné příkazy rolí, `status` vypisuje větev Fluxu a ConfigMapu. Měřicí L1c s ostrými tajemstvími v Key Vaultu = SKIP.
- 2026-11-20: P4-11 hotovo na AKS (101/101 PASS + 24 INFO + 1 SKIP, 2 běhy) – úkoly z plánu ADR (`ukoly.json`) a smyčka Review → Implementace ≤ 2 kol per úkol (nová verze orchestrátoru
  `d50ffca839ae`), PR jednou po review; eval scénář 2 ostře `Dokonceno` (Z-11201535, 0,2517 USD), nálezy 6–7 (pytest v obrazu, `P0_MAX_TURNS` 24).
- 2026-11-19: první ostrá zakázka z GUI (eval scénář 1, `Z-11192236` → issue #54, PR #55, `Dokonceno`, 0,1147 USD, ~22 min) po pěti pokusech;
  nálezy a opravy v [eval-scenare.md](../organization/eval-scenare.md#nálezy-ze-scénáře-1-2026-11-19-ostrý-běh-na-platformaautonomousplace):
  povinné artefakty rolí s opravným během, bod `role` při chybném běhu (nová verze orchestrátoru `18c35c86197e`), prompty Vývojáře a Reviewera
  (cwd = adresář zakázky, mapování cest), publikace bez zdvojeného prefixu, GUI (varování u chybějícího artefaktu, verdikt a PR v kartě H4).
  Provozně: `cluster live-sync` (ostrá tajemství bez restartu clusteru), `diag` s průběhem zakázky z ledgeru (`grep -a`).
- 2026-11-06: P4-10 hotovo na AKS (100/100 PASS + 23 INFO, run 42289070940) – ostré nasazení na `platforma.autonomous.place` workflow `cloudflare`
  (`tools/cloudflare/cf_setup.py`: zóna, Zero Trust organizace, OTP IdP, service token, Access aplikace + policy, tunnel + ingress, DNS, Key Vault),
  harness `cf_sync`; N3a/N3b PASS proti skutečnému Access. Nález L2b: re-registrace klíčů gateway sonduje hlídacím klíčem (okno 401 po úklidu).
- 2026-11-06: P4-10 kód + měření bez Access (98/98 PASS + 23 INFO, N3a–b SKIP, run 42194513070) – pojmenovaný tunnel + Cloudflare Access: origin ověřuje Access JWT (`ACCESS_DENIED`,
  identita Access v `GUI_LOGIN`), service token harnessu v hlavičkách i v prohlížeči, Key Vault `cloudflare-access-*` (výchozí `none`), checky
  N3a–c (SKIP bez nasazení), `cluster status` hlásí režim vstupu. Ostré nasazení = Adamova doména a účet Cloudflare (postup v sekci P4-10).
- 2026-11-05: P4-9 hotovo na AKS (98/98 PASS + 22 INFO, 2 běhy) – rotace hesla admina Flexible Serveru jako provozní postup: ARM PATCH
  identitou Actions (hodnota v těle requestu) → nová verze v Key Vaultu → ESO force-sync → nové pody Keycloaku, gateway a aplikace; okno 105 s,
  staré heslo odmítnuto; workflow `rotate` group `pg-admin`; poslední ruční postup z tabulky P4-7 odstraněn. Nálezy: assertion azure/login
  platí 5 min → harness si obnovuje přihlášení novým OIDC tokenem; kandidáti Entra ID autentizace a služební role per konzument.
- 2026-11-05: P4-8 hotovo na AKS (96/96 PASS + 21 INFO, 4 běhy) – rotace hesel DB rolí bez restartu: Secrety jako soubory v podech, aplikace
  watcher → `ALTER ROLE`, paměť a Governance MCP DSN ze souboru per spojení; okno 77–123 s místo ~6 min. Nálezy: strop tenanta bez okna
  (→ 30 d), plný PVC ClickHouse tiše zahazoval spany ledgeru (→ systémové logy vypnuté, TTL 7 d, E4d, akce `diag` a `clickhouse-retention`).
- 2026-11-04: P4-7 hotovo na AKS (93/93 PASS + 20 INFO, 1 běh) – rotace tajemství jako provozní postup: nová verze v Key Vaultu → ESO force-sync → konzument
  (lidé a admin Keycloaku admin API, admin obnoven předchozí verzí z Key Vaultu; DB role restart aplikace → paměť + governance); workflow `rotate`,
  Terraform hodnoty po založení nepřepisuje. Nálezy: okno rotace = restart aplikace (~6 min), verze KV jako zdroj staré hodnoty.
- 2026-11-04: P4-6 hotovo na AKS (90/90 PASS + 19 INFO, 3 běhy) – hesla lidí harnessu (adam, bea, platform-admin, probe) z Key Vaultu (Terraform
  `random_password`) přes ESO Secret `keycloak-humans`; realm JSON z Gitu nese jen placeholdery `${KC_HUMAN_PW_*}` (Keycloak je při importu
  dosadí z env), běžící realm otočil harness admin API; harness a promo čtou hesla ze Secretu. Nálezy: patche env podle indexu zastavily Flux,
  migrace jednorázová (rotace = kandidát), Keycloak 400 `invalid_grant`.
- 2026-11-03: P4-5 hotovo na AKS (89/89 + 18 INFO, 4 běhy) – brute-force detekce Keycloaku (dočasný zámek 5 selhání → 60 s … 15 min, realm
  z Gitu přes admin API), rate limit `/agui/login` + `/agui/refresh` na veřejném listeneru (20/min/IP, 300/min, 429 + Retry-After), audit
  `GUI_LOGIN` s `via` a hashem IP, idle odhlášení GUI 30 min a keepalive mandátu jen při aktivitě. Nálezy: admin token 60 s, quick-login zámek,
  resume z GUI přes tunel opakovat, ledger gateway eventually consistent.
- 2026-11-02: P4-4 hotovo na AKS (86/86 + 17 INFO, 8 běhů) – vstup do GUI/AG-UI přes Cloudflare Tunnel (sidecar `cloudflared`, veřejný listener
  jen GUI + AG-UI + /health, žádná veřejná IP ani LB, egress :7844); měření přes tunel místo `kubectl port-forward`; quick tunnel bez účtu pro
  měření, pojmenovaný tunnel + Access (token a hostname v Key Vaultu) pro stálou adresu. Nálezy: sidecar musí selhávat měkce (CA certifikáty,
  smyčka), quick tunnel mění hostname s každým restartem podu, tunel ukončovaného podu chvíli přežívá.
- 2026-11-02: P4-3 hotovo na AKS (84/84 + 17 INFO, 4 běhy) – gateway bez catch-all mocku (neznámý alias → 404), GC klíčů i pro pozastavené zakázky
  (první úklid 203 zakázek / 1015 klíčů) s obnovou klíčů při resume, selhání publikace na GitHub jako rozhodovací bod `publikace` (opakovat / pozastavit)
  místo FAILED; tři ze čtyř běhů padly na tunel port-forward měřicí cesty. Promo video (`tools/promo`, workflow `promo`) natočeno na témže clusteru.
- 2026-11-01: založeno; P4-1 návrh a kód (obnova mandátu z GUI).
- 2026-11-01: P4-1 hotovo na AKS (79/79 + 14 INFO, 4 běhy) – nálezy: dvojí import `app.py` (stav v modulu ⇒ jedna replika), registr = poslední běh role.
- 2026-11-02: P4-2 hotovo na AKS (82/82 + 15 INFO, 9 běhů) – živý model i GitHub jen přes gateway, klíč i PAT jen v Key Vaultu, flag `live` zakázky z GUI, zapojení měřené bez tajemství (401 z obou upstreamů); nálezy: dvojí prefix aliasu = tichý mock (catch-all `*` pro ostré prostředí odstranit), výkon `GET /threads` při stovkách zakázek, ConfigMap klíčů u limitu, tunel port-forward v harnessu. Ostrý běh `p4-2-live` čeká na ostrá tajemství v Key Vaultu a Adamův pokyn.
