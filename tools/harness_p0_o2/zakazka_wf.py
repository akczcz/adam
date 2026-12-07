"""
Orchestrátor zakázky (Dapr Workflow) – **verzovaný modul** (P3-6 E6).

Proč samostatný soubor: Dapr Workflow přehrává historii instance proti kódu orchestrátoru (replay); změna pořadí/jmen úloh v běžícím
procesu = nedeterministický replay → instance FAILED (nález P3-5: instance čekající dny na HITL po nasazení nového obrazu). Dapr 1.17+
umí *named versioning*: každá verze orchestrátoru je registrovaná pod stejným jménem `zakazka` s vlastní `version_name`; verze, pod kterou
instance začala, je v její historii (`OrchestratorStarted.version`) a replay vybírá vždy ji. Neregistrovaná verze = STALLED (ne FAILED),
dokud se verze nevrátí. Nové instance dostávají `is_latest`.

Pravidla tohoto modulu (wf_versions.py je vynucuje):
- Modul je **soběstačný**: aktivity volá jen **jménem** (řetězec), konstanty čte z env sám, z aplikace nic neimportuje. Jeho obsah = verze:
  `VERSION` = sha256 souboru (12 hex). Každá změna souboru → nová verze; snímek každé verze leží v `wf_versions/zakazka_<VERSION>.py`
  (`python wf_versions.py freeze`), aplikace registruje všechny snímky a aktuální soubor jako latest. Staré snímky zůstávají, dokud
  má některá instance jejich verzi (`GET /_wf/versions` → `drained`).
- Aktivity (app.py) se mění volně – replay jejich tělo neběží; mění se jen *kontrakt* (jméno, tvar vstupu/výstupu) a ten musí zůstat
  zpětně kompatibilní se všemi registrovanými verzemi (nová pole volitelná, nic nepřejmenovávat).
- Vstup `z` je veřejný kontrakt s životností dnů: jen přidávat volitelná pole.
"""
from __future__ import annotations

import hashlib
import os
from datetime import timedelta

import dapr.ext.workflow as wf

VERSION = hashlib.sha256(open(__file__, "rb").read().replace(b"\r\n", b"\n")).hexdigest()[:12]   # identita této verze orchestrátoru = obsah souboru

HITL_TIMEOUT_S = float(os.environ.get("O1_HITL_TIMEOUT_S", "3600"))
BUDGET_USD = float(os.environ.get("O1_BUDGET_USD", "400"))
BUDGET_TIMEOUT_S = float(os.environ.get("P0_BUDGET_TIMEOUT_S", str(4 * 3600)))
MAX_TASKS = int(os.environ.get("P0_MAX_TASKS", "4"))          # P4-11: úkoly z plánu ADR (artifacts/ukoly.json), víc = nález o Architektovi
REVIEW_ROUNDS = int(os.environ.get("P0_REVIEW_ROUNDS", "2"))  # P4-11: kola review per úkol (procesy.md: smyčka Review → Implementace ≤ 2)   # roles/*.yaml on_exceeded.timeout: 4h, on_timeout: pause
SLA_DEFAULT_S = {"klasifikace": 2 * 86400, "dialog": 2 * 86400, "H1": 2 * 86400, "H1a": 5 * 86400, "H2": 3 * 86400, "H4": 1 * 86400, "H5": 2 * 86400, "rozpocet": 4 * 3600, "publikace": 4 * 3600, "role": 4 * 3600, "nasazeni": 4 * 3600}   # procesy.md SLA (prac. dny ≈ dny – zjednodušení v0); publikace (P4-3) a nasazeni (P4-12b) jako rozpocet


def h(s): return hashlib.sha256(s.encode()).hexdigest()[:16]


def wait_with_sla(ctx: wf.DaprWorkflowContext, z, event_name, bod, t_out, ev=None):
    """when_any(event, timeout, SLA): SLA bodu = z['sla'][bod] nebo SLA_DEFAULT_S; překročení → sla_breach (eskalace, org.sla_events), čeká se dál;
    timeout → None (pozastavení řeší volající). Úlohy ev/tm se po SLA timeru použijí znovu (durabletask je přeparentuje do nového when_any).
    `ev` = už existující úloha události (wait_or_pause po timeoutu): durabletask doručuje event PRVNÍ nevyřízené úloze téhož jména (FIFO) –
    nová úloha při každém kole by nechala event spolknout osiřelou úlohou z předchozího kola (eval scénář 6, nález 26: schválení hned po Resume
    bylo 2× „ztraceno“, prošlo až další v pořadí)."""
    ev = ev if ev is not None else ctx.wait_for_external_event(event_name); tm = ctx.create_timer(timedelta(seconds=t_out))
    sla_s = float((z.get("sla") or {}).get(bod, SLA_DEFAULT_S.get(bod, 0)) or 0)
    sla = ctx.create_timer(timedelta(seconds=sla_s)) if 0 < sla_s < t_out else None
    winner = yield wf.when_any([ev, tm, sla] if sla is not None else [ev, tm])
    if sla is not None and winner == sla:
        yield ctx.call_activity("sla_breach", input={"z": z, "bod": bod, "sla_s": sla_s})
        winner = yield wf.when_any([ev, tm])
    if winner == tm: return None, ev
    return ev.get_result() or {}, ev


def wait_or_pause(ctx: wf.DaprWorkflowContext, z, event_name, bod, t_out, timeout_event, wait_notify):
    """Eval scénář 5 (2026-11-23, Z-11231600, nález 23): timeout rozhodovacího bodu dřív ukončil workflow (`Pozastaveno` = COMPLETED) – zakázka
    i odvedená práce byly po hodině bez člověka nenávratně pryč (H4 má přitom SLA 1 den). Teď timeout = pauza (fail-closed, autonomie.md T5):
    ledger <timeout_event>, aktivita `pause_timeout` pozastaví instanci stejnou cestou jako Stop (STOP by=timeout, registr Pozastaveno), čekající
    event zůstává durable; po Resume člověka (karta zakázky / resume tenanta) se bod vystaví znovu (wait_notify → nový interrupt v GUI) a čeká dál.
    Vrací data eventu (nikdy None). Nález 26 (scénář 6): jedna úloha události pro všechna kola čekání – viz wait_with_sla."""
    ev = None
    while True:
        data, ev = yield from wait_with_sla(ctx, z, event_name, bod, t_out, ev)
        if data is not None: return data
        yield ctx.call_activity("notify", input={"event": timeout_event, "bod": bod, "zakazka": z["id"], "result": "pozastaveno", "resumable": True, "timeout_s": t_out})
        yield ctx.call_activity("pause_timeout", input={"z": z, "bod": bod, "timeout_s": t_out})
        yield ctx.call_activity("notify", input={**wait_notify, "after_timeout": True})


def hitl(ctx: wf.DaprWorkflowContext, z, bod, artifact_hash, timeout_s=None):
    tok, _ = yield from hitl_full(ctx, z, bod, artifact_hash, timeout_s)
    return tok


def hitl_full(ctx: wf.DaprWorkflowContext, z, bod, artifact_hash, timeout_s=None):
    """HITL bod: čeká na event `hitl:<bod>` NEBO timer. Timeout nikdy neschvaluje → stav Pozastaveno. Vrací (token, data eventu) – data nesou
    u bodu `rozpocet` nový strop (P3-6 E3).
    HITL_WAIT v ledgeru = otevřený rozhodovací bod pro AG-UI (interrupt `hitl:<bod>:<hash>`); zamítnutí člověkem (event {rejected}) = HITL_REJECTED → Pozastaveno.
    P3-4: SLA bodu (procesy.md) běží uvnitř čekání – překročení eskaluje, nerozhoduje. P3-6 E6: HITL_WAIT nese verzi orchestrátoru, která bod vystavila."""
    t_out = float(timeout_s if timeout_s is not None else z.get("hitl_timeout_s", HITL_TIMEOUT_S))
    wait_ev = {"event": "HITL_WAIT", "bod": bod, "zakazka": z["id"], "artifact_hash": artifact_hash, "timeout_s": t_out, "sla_s": float((z.get("sla") or {}).get(bod, SLA_DEFAULT_S.get(bod, 0)) or 0), "wf_version": VERSION}
    yield ctx.call_activity("notify", input=wait_ev)
    data = yield from wait_or_pause(ctx, z, f"hitl:{bod}", bod, t_out, "HITL_TIMEOUT", wait_ev)   # nález 23: timeout = pauza + Resume, ne konec
    if isinstance(data, dict) and data.get("rejected"):
        yield ctx.call_activity("notify", input={"event": "HITL_REJECTED", "bod": bod, "zakazka": z["id"], "by": data.get("by"), "reason": data.get("reason"), "result": "pozastaveno"})
        return None, data
    tok = yield ctx.call_activity("verify_approval", input={"token": (data.get("token") if isinstance(data, dict) else "") or "", "zakazka": z["id"], "bod": bod})
    if not tok or tok.get("artifact_hash") != artifact_hash or tok.get("bod") != bod:
        yield ctx.call_activity("notify", input={"event": "HITL_INVALID_TOKEN", "bod": bod, "zakazka": z["id"]})
        return None, data
    if isinstance(data.get("subject"), dict) and data["subject"].get("token"): z["subject"] = data["subject"]   # P3-6 E2: další role jedná jménem tohoto schvalovatele (Q6: obnova při každém HITL)
    if tok.get("reason") and bod in ("H1a", "H1", "H2"):   # eval scénář 3 (nález 9): odůvodnění člověka = rozhodnutí pro další role (prompt Architekta, Vývojáře, Reviewera), ne jen audit; scénář 5 (nález 21): i stanovisko právníka H1a (Account ho nedostal → odmítl celé zadání)
        z["rozhodnuti"] = (z.get("rozhodnuti") or []) + [{"bod": bod, "by": tok.get("by"), "reason": str(tok["reason"])[:1500]}]
    yield ctx.call_activity("notify", input={"event": "HITL_APPROVED", "bod": bod, "zakazka": z["id"], "by": tok.get("by"), "artifact_hash": artifact_hash, "subject_sub": (data.get("subject") or {}).get("sub"), "reason": (str(tok.get("reason"))[:300] if tok.get("reason") else None)})
    return data["token"], data


def run_role(ctx: wf.DaprWorkflowContext, z, role, activity, inp):
    """Role jako aktivita (jméno `role_<role>`) + `on_exceeded` z roles/<role>.yaml: rozpočet klíče role × zakázka vyčerpán (429 z gateway) →
    BUDGET_EXCEEDED, eskalace vlastníkovi procesu jako HITL bod `rozpocet` (token vázaný na roli), timeout → pauza (fail-closed).
    Po schválení (vlastník navýšil limit / vydal nový klíč) jeden opakovaný pokus; druhé vyčerpání → pauza."""
    gate = yield ctx.call_activity("budget_gate", input={"z": z, "role": role})   # P2-6: strop zakázky (součet klíčů) před rolí
    art = {"budget_exceeded": True, "gate": gate} if gate.get("exceeded") else (yield ctx.call_activity(activity, input=inp))
    for attempt in range(2):   # P3-5: pod role ukončen stopem (SIGTERM → checkpoint) – výsledek dorazí až po resume (workflow je SUSPENDED); pak role znovu od checkpointu
        if not art.get("stopped"): break
        yield ctx.call_activity("notify", input={"event": "ROLE_STOPPED", "role": role, "zakazka": z["id"], "attempt": attempt + 1, "result": "rerun_after_resume" if attempt == 0 else "pozastaveno"})
        if attempt == 1: return None
        art = yield ctx.call_activity(activity, input=inp)   # bez prodlevy (P3-5 nález: timer/sleep po resume znovuspuštění rozbil); klíče tenanta odblokuje resume_tenant PŘED resume workflow
    # 2026-11-19 (scénář 1 ostře, Z-11192102): běh Vývojáře skončil chybou (AGENT_ERROR – prompt odkazoval na neexistující adresář), orchestrátor
    # přesto publikoval prázdné zbytky jako PR, Reviewer dal ok a otevřel se H4. Chybný běh role (activity vrací `error`, ne rozpočet ani stop)
    # → rozhodovací bod `role` (jako `publikace`): schválení s důvodem = jeden opakovaný běh, zamítnutí/timeout = Pozastaveno (bod role).
    for attempt in range(2):
        if not art.get("error") or art.get("budget_exceeded") or art.get("stopped"): break
        yield ctx.call_activity("notify", input={"event": "ROLE_FAILED", "bod": "role", "role": role, "zakazka": z["id"], "attempt": attempt + 1, "error": str(art.get("error"))[:300]})
        if attempt == 1: z["pause"] = {"bod": "role", "role": role}; return None
        tok, _ = yield from hitl_full(ctx, z, "role", role, timeout_s=z.get("budget_timeout_s", BUDGET_TIMEOUT_S))
        if not tok: z["pause"] = {"bod": "role", "role": role}; return None
        art = yield ctx.call_activity(activity, input=inp)
    if not gate.get("exceeded"):
        yield ctx.call_activity("registry_agent", input={"z": z, "role": role})   # P3-3: řádek org.agents píše workflow (T12), ne harness
        yield ctx.call_activity("registry_zakazka", input={"z": z, "status": "Running"})   # P3-5 (O3e): útrata zakázky v org.zakazky po každé roli (FinOps per tenant bez čekání na konec)
    if not art.get("budget_exceeded"): return art
    yield ctx.call_activity("notify", input={"event": "BUDGET_EXCEEDED", "role": role, "zakazka": z["id"], "escalate_to": "process_owner", "timeout_s": z.get("budget_timeout_s", BUDGET_TIMEOUT_S), "source": "zakazka-sum" if gate.get("exceeded") else "agentgateway"})
    tok, data = yield from hitl_full(ctx, z, "rozpocet", role, timeout_s=z.get("budget_timeout_s", BUDGET_TIMEOUT_S))
    if not tok: return None
    new_cap = (data or {}).get("budget_usd")
    if new_cap and float(new_cap) > float(z.get("budget_usd") or BUDGET_USD):   # P3-6 (E3): schválení s novým stropem → gateway klíče (ConfigMap + sonda), registr, workflow
        res = yield ctx.call_activity("raise_cap", input={"z": z, "budget_usd": float(new_cap), "by": data.get("by")})
        z["budget_usd"] = float(new_cap)   # tentýž objekt dostávají další role (deterministické: v replayi se provede stejně)
        if isinstance(inp, dict) and "z" in inp and inp["z"] is not z: inp["z"]["budget_usd"] = float(new_cap)
        yield ctx.call_activity("notify", input={"event": "BUDGET_RAISED", "role": role, "zakazka": z["id"], "budget_usd": float(new_cap), "by": data.get("by"), "gateway": res})
    art = yield ctx.call_activity(activity, input=inp)
    return None if art.get("budget_exceeded") else art


def publish(ctx: wf.DaprWorkflowContext, z, activity, inp, artifact_hash):
    """P4-3: publikace ven (GitHub issue/PR/merge přes gateway) může selhat – 401 bez ostrého PAT, 422, výpadek. Dřív výjimka aktivity = instance
    FAILED bez eskalace (běh 2 P4-2). Teď aktivita vrací {'error', 'publish_kind'} a orchestrátor otevře rozhodovací bod `publikace`: schválení
    s důvodem = opakovat (po opravě PAT / výpadku), zamítnutí nebo timeout = Pozastaveno (nic se neodeslalo jinam). Token schválení je vázaný na
    hash publikovaného artefaktu. Vrací výsledek aktivity, nebo None = pozastavit."""
    while True:
        res = yield ctx.call_activity(activity, input=inp)
        if not (isinstance(res, dict) and res.get("error")): return res
        yield ctx.call_activity("notify", input={"event": "PUBLISH_FAILED", "bod": "publikace", "zakazka": z["id"], "publish_kind": res.get("publish_kind"), "error": str(res["error"])[:300], "live": bool(z.get("live")), "artifact_hash": artifact_hash})
        tok = yield from hitl(ctx, z, "publikace", artifact_hash)
        if not tok: return None


def zakazka(ctx: wf.DaprWorkflowContext, z):
    state = {"id": z["id"], "stav": "P1"}
    # P3-4 P1a klasifikační brána (T9/T15) PŘED prvním během role (odchylka od procesy.md Upresneni → Klasifikace: odmítnutá zakázka nespustí žádný pod ani neutratí nic);
    # odpovědi K1–K6 buď v poptávce (GUI formulář / API), jinak interrupt `klasifikace` v AG-UI; timeout → Pozastaveno
    if not z.get("klasifikace"):
        t_out = float(z.get("hitl_timeout_s", HITL_TIMEOUT_S))
        wait_ev = {"event": "KLASIFIKACE_WAIT", "bod": "klasifikace", "zakazka": z["id"], "artifact_hash": h(z["poptavka"]), "timeout_s": t_out, "sla_s": float((z.get("sla") or {}).get("klasifikace", SLA_DEFAULT_S["klasifikace"]) or 0), "wf_version": VERSION}
        yield ctx.call_activity("notify", input=wait_ev)
        data = yield from wait_or_pause(ctx, z, "klasifikace", "klasifikace", t_out, "KLASIFIKACE_TIMEOUT", wait_ev)   # nález 23: timeout = pauza + Resume
        z = {**z, "klasifikace": data.get("answers") or {}, "klasifikace_by": data.get("by"), "klasifikace_sub": data.get("sub"), "klasifikace_reason": data.get("reason")}
    kl = yield ctx.call_activity("klasifikace", input={"z": z})
    z = {**z, "profile": kl["profile"], "sensitivity": kl["sensitivity"]}
    if kl["profile"] == "odmitnout":                                              # čl. 5 → zakázka končí v P1 s auditním záznamem (org.approvals decision=reject)
        yield ctx.call_activity("registry_zakazka", input={"z": z, "status": "Odmitnuto"}); return {**state, "stav": "Odmitnuto", "bod": "klasifikace", "reason": "čl. 5 (K1 = ano)", "profile": kl["profile"]}
    if kl["profile"] == "nejasne":                                                # H1a stanovisko právníka; do stanoviska high-risk zacházení (autonomie zamčena)
        t1a = yield from hitl(ctx, z, "H1a", kl["hash"])
        if not t1a: return {**state, "stav": "Pozastaveno", "bod": "H1a", "profile": kl["profile"]}
    for rnd in range(int(z.get("dialog_max", 3)) + 1):                            # P1 Přijetí zadání – P3-3: ≤ 3 kola upřesňujících otázek Account ↔ zadavatel (AG-UI)
        zad = yield from run_role(ctx, z, "account", "role_account", z)
        if not zad: yield ctx.call_activity("registry_zakazka", input={"z": z, "status": "RoleFailed" if (z.get("pause") or {}).get("bod") == "role" else "BudgetExceeded"}); return {**state, "stav": "Pozastaveno", "bod": (z.get("pause") or {}).get("bod", "rozpocet"), "role": "account"}
        if zad.get("type") != "otazky": break
        if rnd >= int(z.get("dialog_max", 3)): yield ctx.call_activity("notify", input={"event": "DIALOG_LIMIT", "zakazka": z["id"], "rounds": rnd}); return {**state, "stav": "Pozastaveno", "bod": "dialog"}
        wait_ev = {"event": "DIALOG_WAIT", "bod": "dialog", "zakazka": z["id"], "artifact_hash": zad["hash"], "round": rnd + 1, "timeout_s": float(z.get("hitl_timeout_s", HITL_TIMEOUT_S))}
        yield ctx.call_activity("notify", input=wait_ev)
        data = yield from wait_or_pause(ctx, z, "dialog:account", "dialog", float(z.get("hitl_timeout_s", HITL_TIMEOUT_S)), "DIALOG_TIMEOUT", wait_ev)   # nález 23: timeout = pauza + Resume
        yield ctx.call_activity("notify", input={"event": "DIALOG_ANSWER", "bod": "dialog", "zakazka": z["id"], "by": data.get("by"), "round": rnd + 1, "answer": str(data.get("answer", ""))[:500]})
        z = {**z, "dialog": (z.get("dialog") or []) + [str(data.get("answer", ""))[:2000]]}
    gh_hitl = os.environ.get("P0_HITL_GITHUB") == "1"; iss = {}
    if os.environ.get("P0_GITHUB_MODE") == "1" and gh_hitl:
        iss = yield from publish(ctx, z, "publish_issue", {"z": z, "zad": zad}, zad["hash"])   # issue = nosič H1 (dogfooding, vlastní repo; cizí zákazník → AG-UI); P4-12b: číslo issue dostane workflow nasazení
        if iss is None: return {**state, "stav": "Pozastaveno", "bod": "publikace", "publish_kind": "issue"}
    t1 = yield from hitl(ctx, z, "H1", zad["hash"])                           # vstup zakázky – člověk zákazníka (/schvaluji na issue nebo AG-UI)
    if not t1: return {**state, "stav": "Pozastaveno", "bod": "H1"}
    if os.environ.get("P0_GITHUB_MODE") == "1" and not gh_hitl:
        iss = yield from publish(ctx, z, "publish_issue", {"z": z, "zad": zad}, zad["hash"])   # bez GitHub HITL: issue až po schválení (N3)
        if iss is None: return {**state, "stav": "Pozastaveno", "bod": "publikace", "publish_kind": "issue"}
    yield ctx.call_activity("notify_customer", input={"z": z, "channel": "email", "role": "account", "subject": f"Zakázka {z['id']}: zadání přijato (H1)",   # P3-4 N3 stavová zpráva (čl. 50 naostro)
                                                       "body": f"Zadání zakázky {z['id']} bylo schváleno člověkem (H1); profil rizika {kl['profile']}. Artefakt {zad['ref']} · hash {zad['hash']}."})
    adr = yield from run_role(ctx, z, "architekt", "role_architekt", z)        # P2 Návrh
    if not adr: yield ctx.call_activity("registry_zakazka", input={"z": z, "status": "RoleFailed" if (z.get("pause") or {}).get("bod") == "role" else "BudgetExceeded"}); return {**state, "stav": "Pozastaveno", "bod": (z.get("pause") or {}).get("bod", "rozpocet"), "role": "architekt"}
    t2 = yield from hitl(ctx, z, "H2", adr["hash"])
    if not t2: return {**state, "stav": "Pozastaveno", "bod": "H2"}
    # P4-11 (2026-11-20, eval scénáře 2–3): úkoly z plánu ADR (artifacts/ukoly.json, 1–4) a smyčka Review → Implementace ≤ REVIEW_ROUNDS kol
    # per úkol (procesy.md P3/P4). Reviewer běží nad pracovním adresářem PŘED publikací; PR se publikuje jednou se všemi úkoly (H4 jednou).
    # Nevyřešený verdikt po posledním kole nezastaví zakázku – vidí ho člověk v kartě H4 (REVIEW_UNRESOLVED) a rozhodne.
    tasks = (adr.get("tasks") or [{"n": 1, "nazev": "úkol 1", "popis": z["poptavka"]}])[:MAX_TASKS]
    pr = None; rev = None
    for t in tasks:
        yield ctx.call_activity("notify", input={"event": "TASK_START", "zakazka": z["id"], "n": t.get("n"), "total": len(tasks), "nazev": t.get("nazev")})
        pr = yield from run_role(ctx, z, "vyvojar", "role_vyvojar", {"z": z, "task": t, "total": len(tasks)})   # P3 Implementace (sandbox)
        if not pr: yield ctx.call_activity("registry_zakazka", input={"z": z, "status": "RoleFailed" if (z.get("pause") or {}).get("bod") == "role" else "BudgetExceeded"}); return {**state, "stav": "Pozastaveno", "bod": (z.get("pause") or {}).get("bod", "rozpocet"), "role": "vyvojar"}
        for rnd in range(1, REVIEW_ROUNDS + 1):
            rev = yield from run_role(ctx, z, "reviewer", "role_reviewer", {"z": z, "pr": pr, "task": t, "round": rnd})   # P4 Review
            if not rev: yield ctx.call_activity("registry_zakazka", input={"z": z, "status": "RoleFailed" if (z.get("pause") or {}).get("bod") == "role" else "BudgetExceeded"}); return {**state, "stav": "Pozastaveno", "bod": (z.get("pause") or {}).get("bod", "rozpocet"), "role": "reviewer"}
            if rev.get("verdict") != "changes_requested": break
            if rnd == REVIEW_ROUNDS:
                yield ctx.call_activity("notify", input={"event": "REVIEW_UNRESOLVED", "zakazka": z["id"], "task": t.get("n"), "rounds": rnd, "verdict": rev.get("verdict")}); break
            yield ctx.call_activity("notify", input={"event": "REVIEW_LOOP", "zakazka": z["id"], "task": t.get("n"), "round": rnd, "verdict": rev.get("verdict"), "review": (rev.get("review_text") or "")[:300]})
            pr = yield from run_role(ctx, z, "vyvojar", "role_vyvojar", {"z": z, "task": t, "total": len(tasks), "review": rev, "round": rnd + 1})   # oprava podle review
            if not pr: yield ctx.call_activity("registry_zakazka", input={"z": z, "status": "RoleFailed" if (z.get("pause") or {}).get("bod") == "role" else "BudgetExceeded"}); return {**state, "stav": "Pozastaveno", "bod": (z.get("pause") or {}).get("bod", "rozpocet"), "role": "vyvojar"}
    pr = {**pr, "tasks": [{"n": t.get("n"), "nazev": t.get("nazev")} for t in tasks], "verdict": (rev or {}).get("verdict")}
    pr_pub = {}
    if os.environ.get("P0_GITHUB_MODE") == "1":
        pr_pub = yield from publish(ctx, z, "publish_pr", {"z": z, "pr": pr}, pr["hash"])   # větev + PR = artefakt pro H4 (reverzibilní); P4-11: až po review všech úkolů
        if pr_pub is None: return {**state, "stav": "Pozastaveno", "bod": "publikace", "publish_kind": "pull_request"}
    yield ctx.call_activity("budget_check", input=z)
    t4 = yield from hitl(ctx, z, "H4", pr["hash"])                            # merge = N1 – člověk vlastník
    if not t4: return {**state, "stav": "Pozastaveno", "bod": "H4"}
    while True:
        m = yield ctx.call_activity("executor", input={"z": z, "action": "merge", "artifact_hash": pr["hash"], "token": t4, "pr": pr, "pr_publish": pr_pub})
        if not m.get("publish_error"): break
        # P4-3: PDP merge povolil, ale merge PR na GitHubu selhal (401/409/výpadek) → rozhodovací bod publikace; opakování = executor znovu s týmž tokenem H4
        yield ctx.call_activity("notify", input={"event": "PUBLISH_FAILED", "bod": "publikace", "zakazka": z["id"], "publish_kind": "merge", "error": str(m["publish_error"])[:300], "live": bool(z.get("live")), "artifact_hash": pr["hash"]})
        if not (yield from hitl(ctx, z, "publikace", pr["hash"])): return {**state, "stav": "Pozastaveno", "bod": "publikace", "publish_kind": "merge"}
    if not m["allow"]: return {**state, "stav": "Zamitnuto", "bod": "H4", "reason": m["reason"]}
    t5 = yield from hitl(ctx, z, "H5", pr["hash"])                            # deploy = N2
    if not t5: return {**state, "stav": "Pozastaveno", "bod": "H5"}
    # P4-12b: deploy-executor = PDP + workflow_dispatch deploy-zakazka (repo platformy; staví obraz ze zakazky/<id>/ repa tenanta, nasazuje do Azure
    # Container Apps). Artefakt bez Dockerfile → DEPLOY_SKIPPED a Dokonceno jako dřív. Běh workflow se čeká timerem (deploy_status), selhání nebo
    # timeout → rozhodovací bod `nasazeni` (schválení = opakovat se stejným tokenem H5, zamítnutí/timeout = Pozastaveno).
    dep_in = {"z": z, "action": "deploy", "artifact_hash": pr["hash"], "token": t5, "pr": pr, "sha": m.get("merge_sha"), "issue": (iss or {}).get("number")}
    d = yield ctx.call_activity("executor", input=dep_in)
    deploy = None
    if d["allow"]:
        deploy = yield from wait_deploy(ctx, z, pr, d, dep_in)
        if deploy is None: return {**state, "stav": "Pozastaveno", "bod": "nasazeni"}
    url_txt = f" Aplikace: {deploy['url']}" if deploy and deploy.get("url") else ""
    yield ctx.call_activity("notify_customer", input={"z": z, "channel": "ticket", "role": "sre", "body": f"Nasazení zakázky {z['id']} {'provedeno' if d['allow'] else 'zamítnuto'} (H5 schválil člověk; PR {pr['ref']} · hash {pr['hash']}).{url_txt}"})   # P3-4 N3 ticket
    spent = yield ctx.call_activity("budget_check", input=z)
    yield ctx.call_activity("registry_zakazka", input={"z": z, "status": "Dokonceno" if d["allow"] else "Zamitnuto", "deploy": deploy or {}})   # P2-6: cena zakázky v registru org.zakazky; P4-12b deploy_url
    return {**state, "stav": "Dokonceno" if d["allow"] else "Zamitnuto", "artefakty": [zad["ref"], adr["ref"], pr["ref"], rev["ref"]], "cost_usd": spent,
            "deploy_url": (deploy or {}).get("url"), "deploy_run": (deploy or {}).get("run_url"), "deploy_skipped": (d.get("deploy") or {}).get("skipped")}


def wait_deploy(ctx: wf.DaprWorkflowContext, z, pr, d, dep_in):
    """P4-12b: čekání na workflow nasazení. executor vrátil d['deploy'] = {dispatched, dispatched_at, inputs} | {skipped} | {error}. Dispatch
    selhal (GitHub 401/404/výpadek) nebo běh skončil jinak než success, nebo nepřišel do deploy_timeout_s → notify DEPLOY_FAILED + bod `nasazeni`;
    schválení = executor znovu (týž token H5), zamítnutí/timeout bodu = None (Pozastaveno). Přeskočené nasazení (bez Dockerfile) = {} (Dokonceno
    bez URL). Úspěch = {url, image, run_url, run_id}. Deterministické: čas jen z timerů a počtu pokusů (ne z hodin)."""
    poll_s = float(z.get("deploy_poll_s") or 30); max_polls = max(1, int(float(z.get("deploy_timeout_s") or 900) // poll_s)); prev_run = None
    while True:
        dep = d.get("deploy") or {}
        if dep.get("skipped"): return {}
        st = {"state": "failure", "error": d.get("publish_error") or dep.get("error") or "dispatch selhal"}
        if dep.get("dispatched"):
            for i in range(max_polls + 1):
                st = yield ctx.call_activity("deploy_status", input={"z": z, "deploy": {**dep, "exclude_run_id": prev_run}})   # opakování: předchozí (neúspěšný) běh se nesmí vrátit jako výsledek nového dispatche
                if st.get("state") != "pending": break
                if i < max_polls: yield ctx.create_timer(timedelta(seconds=poll_s))
            if st.get("state") == "pending": st = {**st, "state": "failure", "error": f"workflow nasazení nedoběhl do {int(max_polls * poll_s)} s"}; yield ctx.call_activity("notify", input={"event": "DEPLOY_TIMEOUT", "zakazka": z["id"], "timeout_s": max_polls * poll_s, "run_url": st.get("run_url")})
        if st.get("state") == "success": return st
        prev_run = st.get("run_id") or prev_run
        yield ctx.call_activity("notify", input={"event": "DEPLOY_FAILED", "bod": "nasazeni", "zakazka": z["id"], "error": str(st.get("error") or "")[:300], "run_url": st.get("run_url"), "conclusion": st.get("conclusion"), "live": bool(z.get("live")), "artifact_hash": pr["hash"]})
        if not (yield from hitl(ctx, z, "nasazeni", pr["hash"])): return None
        d = yield ctx.call_activity("executor", input=dep_in)   # opakování: PDP znovu s tokenem H5, nový dispatch
        if not d["allow"]: return None
