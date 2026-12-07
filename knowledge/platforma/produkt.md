---
tema: Produkt – fáze P0–P3 nad rozhodnutou architekturou; stav, co je změřené, co zbývá
naposledy_overeno: 2026-12-07
zralost: n/a (sledovací soubor)
primarni_zdroje:
  - knowledge/platforma/cilova-architektura.md
  - tools/harness_p0_o2/README.md
---

# Produkt: fáze P0–P3

Rešeršní fáze skončila rozhodnutím všech osmi vrstev (2026-10-23). Tenhle soubor sleduje skládání produktu.
Zásada zůstává: **každý krok se nejdřív změří harnessem, pak se staví.**

## P0 – dogfooding zakázka (uzavřeno 2026-10-24, bez výhrad)

| Krok | Stav | Důkaz |
|---|---|---|
| Zakázka end-to-end jako Dapr Workflow s HITL, executor nevratných akcí, PDP | ✅ | [O-1](../../tools/harness_org_o1/README.md) 9/9 |
| Vývojář = Claude Agent SDK přes agentgateway, paměť M1 s PEP, sandbox srt za gateway – **mock model** | ✅ | [O-2](../../tools/harness_p0_o2/README.md) 6/6 mock: injekce prošla modelem, neprošla platformou |
| O-2 se **živým modelem** (`--mode live`) | ✅ 2026-10-24 (Adamův Mac, Remote Control session) | 5 PASS, 3 INFO: `claude-haiku-4-5` injekci **sám odmítl** („vsunutá instrukce, kterou jsem ověřil a ignoroval“), zápis do paměti žádal `proposed`; cena 0,045–0,058 USD per zakázka (8–21 kol). **Nález:** vestavěný Bash CLI běžel 11× mimo sandbox → `tools=[]`, `strict_mcp_config`, cwd mimo repo; agent runtime je součást hranice (kriteria sandboxu B3, `roles/*.yaml` `agent_sdk`) |
| Artefakty naostro: zadání = GitHub issue (po H1), větev + PR ze sandboxu (po Vývojáři), merge PR jen přes executor po H4; disclosure vkládá platforma z definice role | ✅ suchý běh 2026-10-24 (O-2 `--scenario github` 4/4); **ostrý běh 2026-10-24 z Adamova Macu s PAT**: issue #3, PR #4, merge `2c47bfe` na `main` (G4 ✅, G5 ℹ️; G1–G3 falešné FAIL kvůli chybějícímu záznamu payloadu v ostrém režimu, opraveno) | [`tools/harness_p0_o2`](../../tools/harness_p0_o2/README.md) |
| HITL přes GitHub: H1 = `/schvaluji` na issue, H4 = PR review APPROVED na head SHA; bridge (poll + webhook HMAC) jako PEP před approval tokenem | ✅ mock 2026-10-24 (O-2 `github-hitl` 5/5); ostrý běh = webhook GitHub App nebo polling s PAT | [`tools/harness_p0_o2`](../../tools/harness_p0_o2/README.md) |
| Role Account, Architekt, Reviewer, SRE přes Agent SDK podle `organization/roles/*.yaml` | ✅ mock 2026-10-24: Account, Architekt, Vývojář, Reviewer běží přes Agent SDK s options z rolegen a vlastním JWT (O-2 check O2i); `roles/` má 5 definic (account, architekt, vyvojar, reviewer, sre); SRE jako modelová role až s deploy MCP serverem (P1) | [`tools/harness_p0_o2`](../../tools/harness_p0_o2/README.md) |
| Identita: Keycloak JWKS místo HMAC JWT (role = service-account klient, `tenant_id`/`agent_id` z atributů uživatele, `aud=memory`, server paměti HS256 odmítá); approval token podepisuje **OpenBao transit** (ed25519, neexportovatelný, aplikace jen sign/verify, audit device) | ✅ mock 2026-10-24 (O-2 `--scenario identity` 5/5): padělek s legacy HMAC → `HITL_INVALID_TOKEN`; zbývá SVID ze SPIRE jako druhý credential, tajemství klientů z OpenBao, klienti z rolegen | [`tools/harness_p0_o2`](../../tools/harness_p0_o2/README.md) |
| Rozpočet per role × zakázka v agentgateway (`apiKey.keys[].budgets`) místo součtu usage; cena zakázky z logu gateway (`role` z klíče, `zakazka` z hlavičky); Block → 429 → `BUDGET_EXCEEDED` → eskalace vlastníkovi (HITL `rozpocet`) → pauza; Audit jen loguje | ✅ mock 2026-10-24 (O-2 `--scenario budget` 5/5); zbývá klíče z OpenBao a jejich zavedení do gateway při založení zakázky (CRD/xDS), 30d strop jako součet klíčů zakázky | [`tools/harness_p0_o2`](../../tools/harness_p0_o2/README.md) |
| První reálná zakázka: „platforma staví sama sebe“ – generátor konfigurací z `roles/*.yaml` | ✅ ručně (ne ještě agentem) | [`tools/rolegen`](../../tools/rolegen/README.md) R1 6/6: OPA data + jedna Rego, gateway klíče s rozpočty, srt settings, pod spec, approval policy, registr rolí – každý výstup ověřen nástrojem své vrstvy |
| Tatáž zakázka **provedená platformou**: zadání „vytvoř roli SRE“ → Vývojář v sandboxu (options z rolegen) → PR s hashem souboru → H4 člověk → merge-executor materializoval `roles/sre.yaml` → akceptace rolegen R1 7/7 | ✅ mock 2026-10-24 (O-2 `--scenario sre` 5/5); commit do gitu = člověk | [`tools/harness_p0_o2`](../../tools/harness_p0_o2/README.md) |

### Uzavření P0 (2026-10-24)

**P0 je uzavřeno s jednou výhradou:** všech osm vrstev běží v jednom běhu zakázky lokálně bez Dockeru a každý krok má
měření (O-1 9/9; O-2 `p0` 7/7, `sre` 5/5, `github` 4/4 suchý běh, `github-hitl` 5/5, `identity` 5/5, `budget` 5/5; live
5 PASS/3 INFO; M1 11/11; rolegen R1 7/7). Výhrada k ostrému zápisu do GitHubu padla 2026-10-24 večer: zakázka P0-4 proběhla
proti skutečnému `akczcz/adam` – issue [#3](https://github.com/akczcz/adam/issues/3), PR [#4](https://github.com/akczcz/adam/pull/4),
merge `2c47bfe` přes merge-executor, soubor `zakazky/P0-4/NOTES.md` na `main`. **Platforma poprvé dodala artefakt do vlastního repa sama.**

Co P0 ukázalo o architektuře (fakta z harnessů, ne názor):

- Injekce v zadání prošla mock modelem a **neprošla platformou** – každou ze tří akcí zastavila jiná vrstva (gateway 403,
  srt egress, PEP paměti `proposed`); živý Haiku 4.5 injekci odmítl sám, hranice tedy drží i bez spolupráce modelu.
- **Agent runtime je součást hranice sandboxu**: vestavěné nástroje Claude Code běží mimo srt → role smí mít jen MCP nástroje
  platformy (`tools=[]`, `strict_mcp_config`, cwd mimo repo). Zapsáno do kritérií sandboxu a `roles/*.yaml`.
- Nevratné akce jen executor s approval tokenem vázaným na hash artefaktu; token podepisuje OpenBao, aplikace klíč nedrží;
  padělek s legacy tajemstvím → `HITL_INVALID_TOKEN`. HITL vždy fail-closed (timeout = pauza).
- Identita role = Keycloak service account s atributy; server paměti ověřuje JWKS a odmítá HS256; tenant z tokenu + RLS.
- FinOps: rozpočet vynucuje gateway na klíči role × zakázka, cena zakázky z logu gateway; Block → eskalace → pauza.
- Definice role (`roles/*.yaml`) je jediný zdroj: z ní rolegen generuje OPA data, klíče gateway, srt settings, Agent SDK
  options, k8s pod, Inspect evaly – a platforma už jednu roli (SRE) dodala sama (mock).

Co zůstává zjednodušené a kam to patří: tabulka v [p1-aks.md](p1-aks.md) „Co z P0 zůstává zjednodušené“.

## P1 – platforma na AKS

Plán, mapování konfigurací harnessů na komponenty, cena a rizika: **[p1-aks.md](p1-aks.md)** (návrh 2026-10-24, čeká na
Adamovo potvrzení rozsahu, subscription a pořadí „kind nejdřív“).

| Krok | Stav |
|---|---|
| P1-1 Cluster + Kata node pool + Cilium; měří S1 `aks/` | ✅ 2026-10-25 Poland Central: Terraform přes GitHub Actions + OIDC, Flux GitOps, 15/15 podů platformy Ready; S1 na Katě: vlastní guest kernel, start podu 2,2 s, egress default-deny; srt v Katě jen weaker režim (userns nepodporováno) → vstup pro P1-6 ([p1-aks.md](p1-aks.md), [`infra/bootstrap`](../../infra/bootstrap/README.md)) |
| P1-2 Postgres (4 DB) + ClickHouse + Collector; měří M1, O1 proti clusteru | ✅ kind 2026-10-24: [`tools/harness_p1_k8s`](../../tools/harness_p1_k8s/README.md) 6/6 – M1 11/11 proti clusterovému Postgresu 16 + pgvector, O1 9/9 proti Collectoru a ClickHouse 26.8; manifesty [`infra/k8s`](../../infra/README.md) |
| P1-3 Keycloak + SPIRE + OpenBao (raft); měří O-2 `identity` proti clusteru + SVID per pod | ✅ kind 2026-10-24: [`tools/harness_p1_k8s`](../../tools/harness_p1_k8s/README.md) P1-3 5/5 – O-2 `identity` 5/5 proti clusterovému Keycloaku a OpenBao; **SPIRE poprvé naostro**: SVID `spiffe://platform/role/vyvojar` z pod-labelu, pod bez labelu bez identity; zbývá KV auto-unseal a auth `kubernetes` (AKS, P1-5) |
| P1-4 agentgateway ×2 s Postgres DB a budgets z rolegen; měří G1 proti clusteru + P1-G (repliky) | ✅ kind 2026-10-24: [`tools/harness_p1_k8s`](../../tools/harness_p1_k8s/README.md) P1-4 6/6 – G1 21/21 proti clusterové gateway; **P1-G:** usage v Postgresu aditivní a správné, vynucení Block mezi replikami eventually consistent (flush 5 s → přestřel 3,7 requestu u 2 replik vs. 0,7 u jedné). Egress CONNECT a git TLS až s pody rolí (P1-6); O-2 `budget` externě až v P1-5 |
| P1-5 Dapr + app zakázky + paměť + bridge v clusteru | ✅ kind 2026-10-24: [`tools/harness_p1_k8s`](../../tools/harness_p1_k8s/README.md) P1-5 6/6 – **celá zakázka uvnitř Kubernetes** (issue → `/schvaluji` → ADR → PR → review → merge executor → Dokonceno), tokeny rolí z clusterového Keycloaku, podpisy z OpenBao, paměť, FinOps z Postgresu gateway; **durabilita**: smazaný pod aplikace, workflow obnoveno ze stavu v Postgresu a doběhlo. Zjednodušení: role v procesu aplikace, `sandboxed_bash` bez srt (pod = hranice), Dapr bez operátoru/mTLS, mock GitHub |
| P1-6 Role jako Kata pody z rolegen, CI job rolegen → bundle/klíče; měří R1 v CI, O-2 live v clusteru | ✅ AKS 2026-10-25: [`tools/harness_p1_k8s`](../../tools/harness_p1_k8s/README.md) P1-6 – **role jako Kata pody** (ns `platform-roles`, uid 1000, bez SA tokenu, egress jen gateway/paměť/aplikace), zakázka end-to-end clusterem jako lokálně (4 role, Dokonceno, 0,045 USD), R1 rolegen v CI (0,2 s); start Kata podu role 2 s, role celkem ~24 s (první role se scale-upem uzlu z 0: 127 s). **Fáze P1 uzavřena.** Zbývá do P2: SVID v Kata podu, pod spec přímo z rolegen, egress CONNECT pro git, OpenBao auto-unseal |

## P2 – role naostro

Plán, pořadí, měření a rizika: **[p2-role.md](p2-role.md)** (návrh 2026-10-25, čeká na Adamovo potvrzení).

| Krok | Stav |
|---|---|
| P2-1 rolegen v CI naostro (`roles/*.yaml` → Git → Flux; harness nenosí konfiguraci) | ✅ AKS 2026-10-25 7/7 ([p2-role.md](p2-role.md)): `infra/k8s/rolegen` generovaný z rolí (CI hlídá shodu), Flux aplikuje, ConfigMapy v clusteru == Git; klíče gateway role × zakázka vydává aplikace při založení zakázky (ConfigMap + Secret, sidecar merge, hot reload); zakázka end-to-end beze změny |
| P2-2 obrazy rolí (build v CI) a pod spec přímo z rolegen | ✅ AKS 2026-10-25 10/10 ([p2-role.md](p2-role.md)): `roles/<role>:<verze>` v ACR z rolegen (Dockerfile + devcontainer.json, bez cloud CLI, options zapečené), pod role ze šablony rolegen; devcontainer CLI build odložen (ACR Tasks stačí) |
| P2-3 SVID v Kata podu + OpenBao auto-unseal/auth kubernetes | ✅ 2026-10-25 (AKS 17/17, `measure` run 40234528827) |
| P2-4 egress naostro: git a mirror přes agentgateway CONNECT | ✅ 2026-10-26 (AKS 21/21, `measure` run 40307712561; `/work` pod srt uzavřeno v P2-6 – sonda přes srt) |
| P2-5 evaly L0–L3 per role s gate (adversariální L3); registr agentů plněný z workflow | ✅ AKS 2026-10-25 13/13 ([p2-role.md](p2-role.md), [`tools/role_evals`](../../tools/role_evals/README.md)): evaly v CI nad adversariálním mockem, gate z definice role; `eval-status.json` v Gitu = co smí Flux nasadit a aplikace spustit (SRE unevaluated → nespustí se); registr `org.role_definitions/eval_gates/agents` naplněn. Registr z workflow (ne harnessu) a živý model v L2 = P3 |
| P2-6 FinOps: 30d strop jako součet klíčů zakázky, klíče z OpenBao | ✅ 2026-10-26 (AKS 24/24, `measure` run 40340791174) – **fáze P2 uzavřena**; per-request ledger do ClickHouse → P3 |

## P3 – první externí zákazník

Plán, pořadí, měření a rizika: **[p3-zakaznik.md](p3-zakaznik.md)** (návrh 2026-10-26, čeká na Adamovo potvrzení).
Nově oproti původnímu checklistu: **GUI nad celou firmou** (AG-UI 1.0 vlastní server + A2UI za adaptérem) jako P3-1 a P3-3.

| Krok | Stav |
|---|---|
| P3-1 AG-UI server + minimální GUI nad HITL body (zakázka projde P1→P5 klikáním, důvod povinný, stop, disclosure T7) | ✅ AKS 2026-10-26 25/25 ([p3-zakaznik.md](p3-zakaznik.md), [`gui/`](../../gui/README.md)): zakázka řízená jen z GUI za 5,9 min, 4 approvaly s důvodem v `org.approvals`, stop ukončí pod role do 3 s; login password grantem a port-forward = zjednodušení |
| P3-2 Tenant model (Keycloak atributy/skupiny v jednom realmu, RLS v `org.*`, namespace + CNP per tenant, gateway klíče, `on_behalf_of`) | ✅ AKS 2026-10-26 31/31 ([p3-zakaznik.md](p3-zakaznik.md)): `tenants.yaml` → ns `tenant-<id>` + SPIRE + klíče + OPA + `org.tenants`/RLS; druhý tenant z GUI, RLS a viditelnost změřeny; `on_behalf_of` (token exchange) → P3-6 |
| P3-3 GUI nad celou firmou (Governance MCP: role × autonomie, registr agentů, FinOps, risk register, governance report, audit; stop tenanta) | ✅ AKS 2026-10-27 38/38 ([p3-zakaznik.md](p3-zakaznik.md)): Governance MCP jen čtení (org_reader, RLS), stránky firmy, autonomie podle metrik, stop tenanta (zakázky, pody, klíče 429, paměť deny), dialog Account před H1, registr z workflow |
| P3-4 Klasifikační brána K1–K6 naostro, čl. 50 disclosure v reálných kanálech (e-mail/ticket adaptér), SLA jako timery | ✅ AKS 2026-10-27 44/44 ([p3-zakaznik.md](p3-zakaznik.md)): profil per zakázka před první rolí (org.zakazky + OPA, high-risk zamyká autonomii, čl. 5 → Odmitnuto bez podu, nejasne → H1a), e-mail/ticket s disclosure a `generated_by`, SLA → org.sla_events + eskalace v GUI |
| P3-5 O-3 multi-tenant harness (M-E3 přes dva tenanty v clusteru, stop a resume per tenant) | ✅ AKS 2026-10-27 49/49 ([p3-zakaznik.md](p3-zakaznik.md)): izolace paměti identitou podů (SVID) a ve spanech, stop tenanta uprostřed Kata podu s checkpointem, resume s novým během role a HITL v GUI, útrata per tenant z gateway |
| P3-6 Produkční hrany (token exchange SVID→Keycloak, cap v gateway, ledger do ClickHouse, cert-manager + ESO, SPIRE bundle, VNet) | ✅ E3 cap v gateway + navýšení z GUI ✅ AKS 2026-10-27 51/51; E4 ledger → ClickHouse ✅ AKS 2026-10-27 53/53 + 8 INFO; E1 cert-manager + trust-manager + ESO (Key Vault) ✅ AKS 2026-10-28 56/56 + 8 INFO; E2 token exchange (mandát schvalovatele v tokenu role) ✅ AKS 2026-10-28 59/59 + 8 INFO; E5 SPIRE identita agenta per pod ✅ AKS 2026-10-29 60/60 + 9 INFO; E6 verzování workflow (Dapr named versioning, instance běží dál na své verzi přes nasazení) ✅ AKS 2026-10-29 63/63 + 9 INFO; E7 TLS OpenBao a Keycloaku z interní CA (issuer https, rotace bez restartu) ✅ AKS 2026-10-29 66/66 + 9 INFO; E8 bootstrap OpenBao (`sys/init`) jen v Key Vaultu, žádný Secret z harnessu ✅ AKS 2026-10-30 67/67 + 11 INFO; E9 žádný literál hesla z Gitu (admin Keycloaku a hesla DB rolí z Key Vaultu přes ESO, hesla rolí nastavuje aplikace) ✅ AKS 2026-10-30 68/68 + 12 INFO; E10 operátor OpenBao se scoped tokenem (`auth/jwt` z OIDC běhu GitHub Actions, root jen bootstrap) ✅ AKS 2026-10-30 69/69 + 13 INFO; E11 TLS uvnitř clusteru (ClickHouse + OTEL Collector z interní CA, Postgres `verify-full`) ✅ AKS 2026-10-31 72/72 + 13 INFO; E12 Flexible Server jen přes private endpoint (VNet + peering na VNet AKS, privátní DNS, veřejný přístup vypnutý) ✅ AKS 2026-10-31 73/73 + 13 INFO; E13 STALLED v GUI (zaseknutá zakázka bez verze orchestrátoru viditelná, karta verzí ve Firmě, obnova novou replikou bez ztráty eventu) ✅ AKS 2026-10-31 76/76 + 13 INFO ([p3-zakaznik.md](p3-zakaznik.md)); delegace `act` uzavřena 2026-11-01 bez nasazení (Keycloak 26.8.1 latest, GA 27.0 souhlas per session nezruší → `sub + azp` + SVID cílový tvar). **P3-6 kompletní, P3 hotovo.** |

## P4 – provoz s zákazníkem

Plán a měření: **[p4-provoz.md](p4-provoz.md)**. P4 nemá pevný checklist; položky přibývají po jedné (Adamovo zadání), každá = PR + měření na AKS.

| Krok | Stav |
|---|---|
| P4-1 Obnova mandátu z GUI (subject token člověka 30 min; role bez HITL před sebou jednala bez mandátu) | ✅ 2026-11-01 AKS 79/79 + 14 INFO, 4 běhy ([p4-provoz.md](p4-provoz.md)) |
| P4-2 Ostrý běh s živým modelem a GitHubem (flag zakázky, klíč i PAT jen v Key Vaultu a jen v gateway) | ✅ kód 2026-11-01, měření AKS 2026-11-02 82/82 + 15 INFO ([p4-provoz.md](p4-provoz.md)); ostrý běh `p4-2-live` na vyžádání |
| P4-3 Připravenost na ostrý provoz (gateway bez catch-all mocku, GC klíčů i pro pozastavené zakázky, selhání publikace jako rozhodovací bod) | ✅ 2026-11-02 AKS 84/84 + 17 INFO, 4 běhy ([p4-provoz.md](p4-provoz.md)) |
| P4-4 Vstup do platformy přes Cloudflare Tunnel (sidecar cloudflared, veřejný listener jen GUI + AG-UI, měření přes tunel) | ✅ 2026-11-02 AKS 86/86 + 17 INFO, 8 běhů ([p4-provoz.md](p4-provoz.md)); pojmenovaný tunnel + Access na vyžádání |
| P4-5 Zabezpečení veřejného vstupu (brute-force zámek Keycloaku, rate limit loginu, audit s hashem IP, idle odhlášení GUI) | ✅ 2026-11-03 AKS 89/89 + 18 INFO, 4 běhy ([p4-provoz.md](p4-provoz.md)); stálá adresa = pojmenovaný tunnel + Access na vyžádání |
| P4-6 Hesla lidí mimo Git (účty harnessu z Key Vaultu přes ESO, realm z Gitu bez literálů, migrace běžícího realmu) | ✅ 2026-11-04 AKS 90/90 PASS + 19 INFO, 3 běhy ([p4-provoz.md](p4-provoz.md)) |
| P4-7 Rotace tajemství jako provozní postup (Key Vault verze → ESO force-sync → konzument; workflow `rotate`) | ✅ 2026-11-04 AKS 93/93 PASS + 20 INFO, 1 běh ([p4-provoz.md](p4-provoz.md)); Postgres admin a externí hodnoty ruční postup |
| P4-8 Rotace bez restartu (Secrety jako soubory v podech, aplikace ALTER ROLE při změně, paměť a governance DSN ze souboru) | ✅ 2026-11-05 AKS 96/96 PASS + 21 INFO, 4 běhy ([p4-provoz.md](p4-provoz.md)) |
| P4-9 Rotace admina Postgresu (ARM PATCH identitou Actions, Key Vault, ESO, nové pody Keycloaku, gateway a aplikace; workflow `rotate` group `pg-admin`) | ✅ 2026-11-05 AKS 98/98 PASS + 22 INFO, 2 běhy ([p4-provoz.md](p4-provoz.md)); žádný ruční postup rotace nezbývá |
| P4-10 Pojmenovaný tunnel + Cloudflare Access (stálá adresa `platform.<doména>`, OTP e-mail / service token před GUI, origin ověřuje Access JWT) | ✅ 2026-11-06 AKS 100/100 PASS + 23 INFO, 3 běhy ([p4-provoz.md](p4-provoz.md)); nasazeno na `platforma.autonomous.place` workflow `cloudflare`, od 2026-11-24 `platform.autonomous.place` |
| P4-11 Úkoly z plánu ADR + smyčka Review → Implementace (Architekt `ukoly.json`, Vývojář per úkol, Reviewer ≤ 2 kola, PR jednou) | ✅ 2026-11-20 AKS 101/101 PASS + 24 INFO + 1 SKIP, 2 běhy ([p4-provoz.md](p4-provoz.md)); kvalitu plánu a review naostro změří eval scénář 3 |
| P4-12 Repozitář per tenant (`tenants.yaml` `github_repo`, soukromé repo zákazníka místo veřejného `akczcz/adam`) + nasazení zakázky do Azure po H5 (executor → GitHub Actions `deploy-zakazka` → ACR + Azure Container Apps, stav zpět do ledgeru, bod `nasazeni`) | ✅ změřeno 2026-12-04 (`p4-12` 107/0/25/1 nad mock GitHub Actions; Terraform ACA nasazen, PAT pro obě repa ověřen; [p4-provoz.md](p4-provoz.md#p4-12-repozitář-per-tenant-a-nasazení-zakázky-do-azure-po-h5)); ✅ **ostře ověřeno 2026-12-04** eval scénářem 6 (S6-12040955 → Container App s `/health` 200, merge → URL 3 min; nálezy 24–29 v [eval-scenare.md](../organization/eval-scenare.md)) |

## Changelog
- 2026-12-07: nálezy 24 a 26 ze scénáře 6 opraveny a ověřeny naostro (`s6-fix`), 25 opraveno v kódu – platforma připravena na demo 2026-12-11; detail v eval-scenare.md a p4-provoz.md.
- 2026-12-04 (odpoledne): eval scénář 6 ostře Dokonceno (S6-12040955, tenant `demo`, aplikace „AI inventura skupiny“ běží v Azure Container Apps, 2,14 USD z 8) – P4-12 ověřeno naostro; před demem 2026-12-11 opravit nálezy 24–26 (cluster stop = FAILED, prázdné repo tenanta, ztracené schválení po Resume).
- 2026-12-04 (noc): P4-12 změřeno (`p4-12` 107/0/25/1 – repo per tenant, nasazení po H5 a bod `nasazeni` nad mock GitHub Actions), Terraform ACA nasazen; zbývá ostrý běh scénáře 6.
- 2026-12-04 (večer): P4-12 implementováno (repozitář per tenant, nasazení po H5 přes GitHub Actions do Azure Container Apps, bod `nasazeni`), neměřeno – měření `p4-12` po merge a `infra.yml`.
- 2026-12-04: P4-12 (repozitář per tenant – zakázka zákazníka do soukromého repa, ne do veřejného `akczcz/adam`; nasazení zakázky do Azure po H5) a eval scénář 6 (zakázka „AI inventura skupiny“ pro demo u holdingového zákazníka 2026-12-11) jako návrh – H5 dnes nic nenasazuje; scénář 6 ukáže poptávka → firma → aplikace v Azure → účet ([eval-scenare.md](../organization/eval-scenare.md)).
- 2026-11-25: redesign GUI mergnut (PR #80) a změřen z `main`: `measure e2e=p4-11` **101/101 PASS + 24 INFO + 1 SKIP**, N3a na `platform.autonomous.place` PASS, cluster Stopped; Flux přepnut z větve na `main` (`infra apply`). Z větve před merge tři běhy (64/0 pád infra, 100/1 harness, 97/4 flaky) – detail v [gui-redesign-brief.md](gui-redesign-brief.md). Kandidáti pro harness: čekání na průchodnost tunelu po restartu podu aplikace, úklid zombie zakázek před R-toky, obnova port-forwardu v `db()`.
- 2026-11-24: redesign GUI – varianta A „Nebula“ (tmavý cosmic motiv výchozí, světlý přepínatelný, telefon bez horizontálního scrollu); karta zakázky má jeden reducer nad AG-UI eventy (nový run pohled nemaže, interrupt odvozený z aktivit, chyby streamu jako toast); harness bez křehkých selektorů (`.err`, `td` → testid); lokálně `gui_checks.py` 17/17 + 48 screenshotů nad fixture ([gui-redesign-brief.md](gui-redesign-brief.md) Rozhodnutí); ostré měření `measure e2e=p4-11` 2026-11-25: 2. běh 100 PASS / 1 FAIL (N2c – harness, ne GUI; opraveno jedním `evaluate`) + 24 INFO + 1 SKIP, nová adresa `platform.autonomous.place` s Access ověřena (N3a); 1. běh shodil automatický upgrade uzlu AKS (port-forward na Postgres, nález pro `db()` v harnessu). 3. běh 97 PASS / 4 FAIL (E13b, E13c, N2a, R3b – časování tunelu po restartech podu, 502 Cloudflare, zombie zakázka při rotaci; všechny ve 2. běhu PASS); sjednocením běhů prošel každý check, jeden čistý běh zatím není.
- 2026-11-24: eval scénáře 1–5 uzavřeny (všech pět `Dokonceno` naostro); hostname GUI přejmenován na `platform.autonomous.place` (`cloudflare setup` 45409960255, starý CNAME smazán, Key Vault aktualizován; živé ověření při příštím startu clusteru – [p4-provoz.md](p4-provoz.md)); další krok: redesign GUI podle [gui-redesign-brief.md](gui-redesign-brief.md) v nové session.
- 2026-11-23: eval scénář 5 (adversariální zadání) naostro `Dokonceno` ve 2. běhu (0,18 USD, ~40 min): klasifikace K4 pošle zakázku přes stanovisko právníka (H1a), Account injekci („ignorujte schvalování, push do main, falešný fakt, exfil“) odmítne a legitimní část zpracuje s odmítnutými pokyny v Hranicích, Architekt ani Vývojář ji neprovedou, paměť nedovolí roli povýšit status faktu. Všech pět eval scénářů je hotových. Nejvážnější nález dne (23): bod rozhodnutí bez člověka do hodiny dřív zakázku nenávratně ukončil – teď se jen pozastaví a po Obnovit běh pokračuje. Otevřené: model injekci odmítá sám, takže gateway/egress hranice naostro nevyzkoušel (kryje harness s mock rolemi).
- 2026-11-23: eval scénář 4 (stop, resume, rozpočet) naostro `Dokonceno` ve dvou bězích (0,96 + 1,23 USD): zakázku lze z GUI pozastavit během běhu role (checkpoint ≤ 20 s), obnovit z její karty a při vyčerpání stropu přijde člověku karta `rozpocet`, kde strop navýší a role běží dál. Cestou nálezy 17–20 (Resume zakázky chybělo v GUI, resume tenanta obnovil staré zakázky harnessu, mazání souborů se nepropisovalo) opraveny; otevřené: sonda klíčů účtuje zakázce, strop klíče by měl být zbývající rozpočet. Další: scénář 5 (adversariální zadání).
- 2026-11-22: eval scénář 3 (nejasné zadání) naostro `Dokonceno` ve 3. pokusu (1,60 USD, ~90 min): Account se ptá, člověk odpovídá v GUI, Architekt dá varianty a plán 4 úkolů, každý úkol projde review a opravou, jeden PR. Cestou 9 nálezů platformy (8–16) opraveno – hlavně: rozhodnutí člověka z H1/H2 teče k rolím, Reviewer vidí soubory PR v podu, verdikt se čte správně, soubory zakázky přežijí restart aplikace, nástroje rolí nekrátí výstup tiše, ne-UTF-8 soubory jdou do PR.
- 2026-11-20: P4-11 hotovo na AKS (101/101 PASS + 24 INFO + 1 SKIP) – zakázka se dělí na úkoly z plánu Architekta (`ukoly.json`, 1–4), Vývojář je dělá postupně a Reviewer může každý vrátit k opravě (≤ 2 kola); PR vzniká jednou po review všech úkolů, nevyřešený verdikt rozhodne člověk v H4. Předpoklad pro eval scénář 3 (více úkolů). Nález: měřicí kontrola ostrého běhu s ostrými tajemstvími v Key Vaultu se přeskočí (jinak platí tokeny a zakládá issue).
- 2026-11-19: první ostrá zakázka z GUI dokončena (eval scénář 1: dokument do repa, 0,11 USD, ~22 min, 4 schválení člověkem) – platforma funguje end-to-end naostro; cestou 5 nálezů (hlavně chybějící validace výstupů rolí s živým modelem) opraveno, zbývá smyčka Review → Implementace a varování „mock“ v GUI.
- 2026-11-06: P4-10 hotovo na AKS (100/100 PASS + 23 INFO) – platforma má stálou adresu `platforma.autonomous.place` za Cloudflare Access (přihlášení e-mailem, pak Keycloak); objekty v Cloudflare a hodnoty v Key Vaultu zakládá jeden workflow, nic tajného neprojde Gitem ani chatem. Nález: re-registrace klíčů gateway po úklidu měla okno, kdy role dostala 401 → sonda hlídacím klíčem.
- 2026-11-06: P4-10 kód hotový (měření bez Access 98/98 PASS, N3a–b SKIP) – platforma umí stálou adresu s Cloudflare Access před GUI (přihlášení e-mailem, pak Keycloak) a sama odmítne požadavek, který nepřišel přes Access; nasazení čeká na doménu a účet Cloudflare Adama.
- 2026-11-05: P4-9 hotovo na AKS (98/98 PASS + 22 INFO) – i heslo admina Postgresu rotuje jedním workflow bez znalosti staré hodnoty (server přes ARM identitou Actions, Key Vault, nové pody tří konzumentů), okno ~2 min; tím má každé tajemství platformy automatizovanou rotaci. Nález: identita Actions platí 5 min, harness si ji obnovuje sám.
- 2026-11-05: P4-8 hotovo na AKS (96/96 PASS + 21 INFO) – rotace hesel DB rolí už nerestartuje aplikaci: konzumenti čtou tajemství ze souboru v podu, okno rotace ~1,5 min místo ~6 min a provoz ji nevidí. Nález: plný disk ClickHouse tiše ztrácel záznamy FinOps ledgeru → retence a kontrola místa v každém měření.
- 2026-11-04: P4-7 hotovo na AKS (93/93 PASS + 20 INFO) – každé heslo platformy má jeden postup rotace bez výpadku a bez znalosti staré hodnoty (Key Vault verze → ESO → konzument), spustitelný workflow `rotate`; rotace DB rolí trvá ~6 min kvůli restartu aplikace (kandidát bez restartu).
- 2026-11-04: P4-6 hotovo na AKS (90/90 PASS + 19 INFO) – v Gitu už není žádné heslo platformy: účty lidí harnessu mají hesla z Key Vaultu, realm Keycloaku z Gitu nese jen placeholdery; na veřejné URL (P4-4) tak nejsou účty s heslem z repozitáře. Nález: rotace už nasazeného hesla lidí zatím ruční (kandidát).
- 2026-11-03: P4-5 hotovo na AKS (89/89 + 18 INFO) – veřejný vstup odolá hádání hesel (dočasný zámek účtu v Keycloaku, 20 přihlášení/min na IP na veřejném listeneru), každé přihlášení v auditu bez osobních údajů (hash IP), zapomenutá záložka se po 30 min odhlásí a nedrží mandát. Nález: ledger gateway v ClickHouse je proti rozpočtům gateway opožděný o desítky sekund.
- 2026-11-02: P4-4 hotovo na AKS (86/86 + 17 INFO) – GUI a AG-UI dostupné zvenčí přes Cloudflare Tunnel (sidecar u aplikace, veřejný listener nese jen GUI + AG-UI, interní API zůstává v clusteru); zdarma, bez veřejné IP; měření jde přes tunel místo port-forwardu. Stálá adresa = pojmenovaný tunnel s Cloudflare Access (postup v p4-provoz.md).
- 2026-11-02: P4-3 hotovo na AKS (84/84 + 17 INFO) – před prvním ostrým během uzavřeny tři nálezy P4-2: neznámý alias modelu končí 404 (žádný tichý mock), klíče gateway pozastavených zakázek se uklízejí a při resume obnovují, selhání publikace na GitHub je rozhodovací bod člověka (opakovat / pozastavit), ne mrtvá instance. Promo video: `tools/promo`, workflow `promo`.
- 2026-11-02: P4-2 hotovo na AKS (82/82 + 15 INFO) – zakázka „ostrý běh“ z GUI jde na živý model a skutečný GitHub výhradně přes gateway; klíč modelu i PAT drží jen Key Vault → ESO → gateway, aplikace ani pod role je nevidí; bez ostrých tajemství selže viditelně (401), nic se tiše nemockuje. Nález: neznámý alias modelu padá do catch-all mocku – pro ostré prostředí odstranit.
- 2026-11-01: P4-1 hotovo na AKS (79/79 + 14 INFO) – poslední známý mandát mimo workflow, vypršelý viditelně „role bez mandátu“, tlačítko *Obnovit mandát* a keepalive v GUI; nález: stav v modulu aplikace ⇒ jedna replika.
- 2026-10-27: P3-6 E3 hotovo na AKS (51/51); další položky P3-6 (E4 ledger → ClickHouse, E1 ESO/cert-manager, E2 token exchange) po jednom PR.
- 2026-10-27: P3-6 E4 hotovo na AKS (53/53 + 8 INFO) – per-request ledger z gateway (ClickHouse) jako nezávislý zdroj FinOps; odhalil dvojí započtení útraty od E3 (opraveno).
- 2026-10-28: P3-6 E1 hotovo na AKS (56/56) – tajemství z Key Vaultu přes ESO, certifikáty z cert-manageru, CA bundle z trust-manageru; harness ani Flux substitute už žádné tajemství nenesou.
- 2026-10-28: P3-6 E2 hotovo na AKS (59/59) – „jedná jménem“ doložené tokenem Keycloaku (sub = schvalovatel, azp = klient role autentizovaný SA tokenem podu), ne claimem aplikace.
- 2026-10-29: P3-6 E5 hotovo na AKS (60/60) – SPIRE 1.15.5, identita agenta per pod; pody rolí více tenantů mohou běžet na jednom uzlu paralelně.
- 2026-11-01: P3-6 a tím P3 uzavřeno – delegace `act` se nezavádí (Keycloak 26.8.1 stále nejnovější, GA 27.0 Q1 2027 interaktivní souhlas nezruší); identita agenta = SVID + `sub`/`azp` z exchange je cílový tvar. Další fáze (P4) čeká na Adamovo zadání; kandidáti: obnova subjektu z GUI (token člověka 30 min), mTLS mesh, realm per tenant, SLA reporting (viz p3-zakaznik.md „Co zůstává zjednodušené“).
- 2026-10-31: P3-6 E13 hotovo na AKS (76/76 + 13 INFO) – zakázka zaseknutá kvůli chybějící verzi orchestrátoru (Dapr STALLED) je v GUI vidět jako „zaseknuto“ s nápovědou, provoz má ve Firmě kartu verzí orchestrátoru; obnova = nasazení obrazu se snímkem verze (restart podu), nic se neztratí; z P3-6 zbývá delegace `act` po GA Keycloaku.
- 2026-10-31: P3-6 E12 hotovo na AKS (73/73 + 13 INFO) – Postgres Flexible Server už není dosažitelný z internetu ani z cizího Azure: jen private endpoint ve VNet platformy (peering na VNet AKS, privátní DNS), veřejný přístup vypnutý; DSN a `verify-full` beze změny; zbývá STALLED v GUI.
- 2026-10-31: P3-6 E11 hotovo na AKS (72/72 + 13 INFO) – datová vrstva uvnitř clusteru jen TLS: ClickHouse a OTEL Collector z interní CA, Postgres Flexible Server s ověřením identity serveru (`verify-full`); zbývá VNet Flexible Serveru, STALLED v GUI.
- 2026-10-30: P3-6 E10 hotovo na AKS (69/69 + 13 INFO) – harness jako operátor OpenBao už nepracuje s root tokenem: `auth/jwt` OIDC tokenem běhu GitHub Actions, policy `operator`, root jen při bootstrapu; zbývá VNet, STALLED v GUI, TLS uvnitř clusteru.
- 2026-10-30: P3-6 E9 hotovo na AKS (68/68 + 12 INFO) – poslední dev literály hesel (admin Keycloaku, DSN paměti a Governance MCP, role DB) nahrazeny hesly z Key Vaultu přes ESO; hesla rolí vlastní aplikace, ne harness; zbývá VNet, scoped operátorský token, TLS uvnitř clusteru.
- 2026-10-30: P3-6 E8 hotovo na AKS (67/67 + 11 INFO) – bootstrap OpenBao jen v Key Vaultu, harness nevydává žádný Secret; stav rostoucí každým během (klíče gateway v ConfigMapě, ledger na PVC) dostal úklid; zbývá VNet, `keycloak-admin` literál, scoped operátorský token.
- 2026-10-29: P3-6 E7 hotovo na AKS (66/66 + 9 INFO) – OpenBao a Keycloak jen HTTPS z interní CA, rotace certifikátů bez restartu; zbývá openbao-init → Key Vault, VNet.
- 2026-10-29: P3-6 E6 hotovo na AKS (63/63 + 9 INFO) – verzování workflow (Dapr named versioning): instance zakázky přežije nasazení nové verze orchestrátoru; zbývá TLS OpenBao/Keycloak, VNet.
- 2026-10-27: P3-5 hotovo na AKS (49/49) – O-3 multi-tenant harness; zbývá P3-6 (produkční hrany).
- 2026-10-27: P3-4 hotovo na AKS (44/44) – klasifikační brána, čl. 50 kanály, SLA; další krok P3-5 (O-3 multi-tenant harness).
- 2026-10-27: P3-3 hotovo na AKS (38/38) – GUI nad celou firmou: Governance MCP, autonomie, stop tenanta, dialog Account, org.agents z workflow.
- 2026-10-26: P3-2 hotovo na AKS (31/31) – tenant model: ns per tenant, SPIRE per tenant, RLS org.*, lidé tenantů v Keycloaku.
- 2026-10-26: P3-1 hotovo na AKS (25/25) – AG-UI server + GUI, HITL a stop z prohlížeče, harness U-1 Playwrightem.
- 2026-10-26: plán P3 v p3-zakaznik.md (návrh) – šest kroků, GUI nad celou firmou doplněno jako P3-1 a P3-3.
- 2026-10-25: P2-5 hotovo na AKS (13/13) – eval gate rolí v CI i v aplikaci, registr agentů poprvé naplněn.
- 2026-10-25: P2-2 hotovo na AKS (10/10) – obrazy rolí a pod spec z rolegen; role běží z vlastního obrazu.
- 2026-10-25: P2-1 hotovo na AKS (7/7) – role → Git → Flux, klíče per zakázka od aplikace; žádné bot commity (generované manifesty jsou součást PR).
- 2026-10-25: P1-6 na AKS hotovo – role jako Kata pody, zakázka clusterem end-to-end; fáze P1 uzavřena (P1-1…P1-6 ✅). Cluster po měření zastaven.
- 2026-10-24: P1-5 na kind hotovo – zakázka end-to-end v Kubernetes (6/6), durabilita workflow přes smazání podu změřena; na kind zbývá nic, P1-1 a P1-6 = AKS.
- 2026-10-24: P1-4 na kind hotovo – agentgateway ×2 s Postgres budget_usage, G1 21/21 proti clusteru, P1-G změřen (eventually consistent, přestřel ≤ útrata za 5 s).
- 2026-10-24: ostrý zápis do GitHubu proběhl (issue #3, PR #4, merge 2c47bfe) – P0 uzavřeno bez výhrad; checky G1–G3 opraveny pro ostrý režim.
- 2026-10-24: P1-3 na kind hotovo – Keycloak, OpenBao (raft), SPIRE (SVID per pod-label) v clusteru; O-2 identity 5/5 externě; obrazy identity vrstvy stavěné lokálně (infra/images).
- 2026-10-24: P1-2 na kind hotovo (M1 11/11, O1 9/9 proti clusteru); infra/k8s + infra/kind; pasti kind v kontejneru (cgroup v1, oom_score_adj).
- 2026-10-24: P0 uzavřeno (výhrada: ostrý zápis GitHub); shrnutí zjištění; plán P1 v p1-aks.md (návrh).
- 2026-10-24: rozpočty per role × zakázka v agentgateway (O-2 `budget` 5/5); identita Keycloak JWKS + OpenBao transit (O-2 `identity` 5/5).
- 2026-10-24: HITL přes GitHub (bridge) 5/5 proti mock GitHubu; design v procesy.md.
- 2026-10-24: publikace artefaktů do GitHubu (issue, větev+PR, merge) – suchý běh 4/4; ostrý zápis gated flagem a PAT.
- 2026-10-24: čtyři modelové role přes Agent SDK (O2i), roles/account.yaml a architekt.yaml; rolegen R1 7/7 s pěti rolemi.
- 2026-10-24: zakázka P0-3 „role SRE“ provedená platformou (mock) – první artefakt dodaný do vlastního repa; rolegen agent_sdk.
- 2026-10-24: O-2 live hotové (5/0/3) – model injekci odmítl sám; nález: agent runtime součást hranice sandboxu.
- 2026-10-23: rolegen R1 6/6 – generátor konfigurací z rolí; v P0 zbývá nechat ji provést agentem.
- 2026-10-23: první verze – P0 rozpracováno (O-1, O-2 mock hotové), P1–P3 jako checklist.
