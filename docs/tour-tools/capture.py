"""Capture the guided tour's screenshots from a freshly started stack (docker compose down -v && docker compose up),
then run build.py. Needs: pip install playwright pillow httpx && playwright install chromium.

Capture tutorial screenshots from the running stack and record hotspot positions.

Hotspots are (locator, label) pairs; each is located after the page is scrolled and stored
as the centre of the element's box in percent of the screenshot, so the site can place
numbered markers precisely.
"""
import io, json, os, re, sys, time
import httpx
from PIL import Image
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "img")
APP, SPR, CAT, TERM, EV = ("http://localhost:8000", "http://localhost:8100", "http://localhost:8200",
                           "http://localhost:8300", "http://localhost:8400")
W, H = 1280, 800
MANIFEST = {}
PID, NHS = 4, None  # Irene Fletcher: care home, dementia, SPR flags

def save(png, name):
    im = Image.open(io.BytesIO(png)).convert("RGB")
    im.save(f"{OUT}/{name}.webp", "WEBP", quality=80, method=6)

def scroll(pg, sel, offset=84):
    if sel is None:
        pg.evaluate("window.scrollTo(0,0)"); return
    el = pg.locator(sel).first
    try:
        el.wait_for(state="attached", timeout=5000)
    except Exception:
        print(f"  ! cannot scroll to {sel}"); pg.evaluate("window.scrollTo(0,0)"); return
    pg.evaluate("([el,o]) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - o)",
                [el.element_handle(), offset])
    pg.wait_for_timeout(150)

def cap(pg, name, url=None, at=None, spots=(), offset=84, full=False):
    if url:
        pg.goto(url); pg.wait_for_load_state("networkidle")
    scroll(pg, at, offset)
    found = []
    for sel, label in spots:
        loc = pg.locator(sel)
        box = None
        for i in range(min(loc.count(), 6)):
            b = loc.nth(i).bounding_box()
            if b and b["width"] > 0 and 0 <= b["y"] + b["height"] / 2 <= H:
                box = b
                if b["height"] < 70:  # use the extent of the text itself for headings and labels
                    r = loc.nth(i).evaluate("e=>{const r=document.createRange();r.selectNodeContents(e);const b=r.getBoundingClientRect();return {x:b.x,y:b.y,width:b.width,height:b.height}}")
                    if r["width"] > 0 and r["width"] < b["width"] * 0.8:
                        box = {**b, "x": r["x"], "width": r["width"]}
                break
        if not box:
            print(f"  ! {name}: hotspot not visible: {sel}"); continue
        x = box["x"] - 16 if box["x"] > 34 else box["x"] + box["width"] + 16
        y = box["y"] + (box["height"] / 2 if box["height"] < 70 else 18)
        found.append({"x": round(min(x, W - 18) / W * 100, 1), "y": round(y / H * 100, 1), "label": label})
    save(pg.screenshot(), name)
    MANIFEST[name] = found
    print(f"  {name}: {len(found)} hotspots")
    json.dump({"nhs": NHS, "pid": PID, "shots": MANIFEST}, open(os.path.join(HERE, "manifest.json"), "w"), indent=1)

def login(pg, pid):
    pg.request.post(f"{APP}/login", form={"practitioner_id": str(pid)})

def main():
    global NHS
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        ctx = b.new_context(viewport={"width": W, "height": H})
        pg = ctx.new_page()

        # 1. Getting started
        cap(pg, "login", f"{APP}/login", spots=[("text=Jo Pennington", "Choose who to act as"),
                                                 ("text=Karen Whitlock", "Each practitioner belongs to a team")])

        # 2. Overview as Jo Pennington
        login(pg, 5)
        cap(pg, "dashboard", f"{APP}/", spots=[
            (".kpi >> nth=2", "Care plan coverage for people with complex needs"),
            ("h2:has-text('worklist')", "Your team's worklist"),
            ("h2:has-text('Next MDT')", "Next MDT and its case list"),
            ("nav[aria-label=Main] >> text=Patients", "Main navigation")])
        cap(pg, "dashboard_lower", at="h2:has-text('Priority cohorts')", spots=[
            ("h2:has-text('Priority cohorts')", "Framework priority cohorts"),
            ("h2:has-text('Risk stratification')", "Risk tiers"),
            ("h2:has-text('Workload')", "Workload by team")])

        # 3. Caseload and the record
        cap(pg, "patients", f"{APP}/patients", spots=[
            ("form.filters", "Filter by cohort, risk tier, team or your own caseload"),
            ("tbody tr >> nth=0", "Highest risk first"),
            ("th:has-text('Care plan')", "Care plan status at a glance")])
        pg.goto(f"{APP}/patients/{PID}")
        NHS = re.sub(r"\D", "", pg.locator("text=/999 ?\\d{3} ?\\d{4}/").first.inner_text())[:10]
        cap(pg, "record_top", at=None, spots=[
            ("p.access", "Why you can see this record, and that the view is audited"),
            ("nav.jump", "Jump to each section"),
            ("h2:has-text('Risk:')", "Every factor in the risk score is shown"),
            ("h2:has-text('Clinical summary')", "Cohorts and condition groups")])
        cap(pg, "record_team", at="#team", spots=[
            ("#team h2", "Teams involved, with their roles"),
            ("#team >> text=Lead", "Named lead professional"),
            ("#team summary", "Add a team directly, for example after an MDT")])
        cap(pg, "record_plan", at="#plan", spots=[
            ("#plan .matters", "Opens with what matters to the person, in their words"),
            ("#plan table", "Goals, each owned by a named team"),
            ("#plan .spr-status", "Whether the plan is published to the SPR")])

        # 4. Working across teams: referral from Jo to Adult Social Care
        teams = {t["name"]: t["id"] for t in []}
        html = pg.content()
        m = re.search(r'<option value="(\d+)">Social Prescribing', html)
        asc = m.group(1) if m else None
        pg.locator("#referrals summary").first.click()
        cap(pg, "record_referrals", at="#referrals", spots=[
            ("#referrals h2", "Referrals in and out for this person"),
            ("#referrals select[name=to_team_id]", "Choose the receiving team"),
            ("#referrals select[name=urgency]", "Urgency"),
            ("#referrals [name=reason]", "Reason, in plain words")])
        if asc:
            pg.request.post(f"{APP}/patients/{PID}/referrals",
                            form={"to_team_id": asc, "urgency": "Routine", "reason": "Lonely since moving to the care home. Would value befriending and help to stay connected with her church."})
        login(pg, 17)  # Dee Harper, social prescribing
        cap(pg, "referrals", f"{APP}/referrals", spots=[
            ("text=Lonely since moving", "The referral arrives in the receiving team's worklist"),
            ("button:has-text('Accept')", "Only the receiving team can accept or decline")])
        acc = pg.locator("button:has-text('Accept')").first
        if acc.count():
            acc.click(); pg.wait_for_load_state("networkidle")
        cap(pg, "referral_accepted", f"{APP}/patients/{PID}", at="#team", spots=[
            ("#team >> text=Social Prescribing and Wellbeing", "Accepting adds the team to the care team")])
        cap(pg, "spr_support", f"{APP}/patients/{PID}", at="#spr", spots=[
            ("#spr .spr-withheld", "The support tier is told what was withheld"),
            ("#spr .card-head span", "Tier and relationship asserted to the SPR")])
        login(pg, 5)
        cap(pg, "tasks", f"{APP}/tasks", spots=[("h1", "Tasks across teams and individuals"),
                                                ("tbody tr >> nth=0", "Each task links to its person and source")])
        pg.goto(f"{APP}/"); pg.wait_for_load_state("networkidle")
        mdt_url = APP + pg.locator("a:has-text('Open case list')").first.get_attribute("href")
        cap(pg, "mdt", mdt_url, spots=[("h1", "The meeting, its date and status"),
                                       ("section.case >> nth=0", "Each person on the case list, with risk and care team"),
                                       ("textarea[name=discussion] >> nth=0", "Record discussion and outcome"),
                                       ("input[name=action_title] >> nth=0", "An agreed action becomes a task")])

        # 5. Information governance as Dee Harper
        login(pg, 17)
        cap(pg, "patients_restricted", f"{APP}/patients", spots=[
            ("tr.masked .restricted >> nth=0", "Restricted: no legitimate relationship and no consent"),
            ("tr.masked >> text=Emergency access >> nth=0", "Emergency access is still possible")], at="tr.masked", offset=260)
        bg = pg.locator("tr.masked a").first.get_attribute("href")
        rurl = APP + bg.replace("/break-glass", "")
        if True:
            pg.goto(APP + bg); pg.wait_for_load_state("networkidle")
            cap(pg, "break_glass", spots=[("textarea, input[name=reason]", "A clinical reason is mandatory"),
                                          ("button[type=submit]", "Access lasts four hours and is flagged")])
            pg.fill("textarea[name=reason], input[name=reason]", "Called by care home: acute confusion, need medication list now.")
            pg.locator("form button[type=submit]").last.click(); pg.wait_for_load_state("networkidle")
        cap(pg, "audit", f"{APP}/audit?bg=1", spots=[("h1", "Every view, change and denial"),
                                                              ("tbody tr >> nth=0", "Break-glass is flagged")])

        # 6. FHIR as Jo
        login(pg, 5)
        cap(pg, "fhir", f"{APP}/patients/{PID}/fhir", spots=[
            ("text=What the bundle contains", "Resources in the bundle"),
            ("th:has-text('UK Core profile')", "Profile each resource declares"),
            ("text=Download JSON", "What another system receives")])

        # 7. SPR panel and console
        cap(pg, "spr_panel", f"{APP}/patients/{PID}", at="#spr", spots=[
            (".spr-card .card-head span", "Access tier and the relationship asserted"),
            (".spr-card >> text=ShCR >> nth=0", "Every item shows its source"),
            (".spr-card >> text=Possible duplicate", "Probable duplicate across coding schemes"),
            (".spr-card .recon, .spr-card >> text=In the SPR but not", "Diagnoses to reconcile into the neighbourhood record"),
            ("text=Open the person's view", "The person's own view of their record")])
        pg.request.post(f"{APP}/spr/publish-all")
        cap(pg, "spr_console", f"{SPR}/", spots=[("h1", "Simulated SPR console"),
                                                ("text=Simulate a hospital event", "Simulate an admission or discharge"),
                                                ("text=Tiered access", "What each access tier may see")])

        # 8. Patient voice
        cap(pg, "patient_view", f"{SPR}/patient-view/{NHS}", spots=[
            ("h2:has-text('My care and support plan')", "The plan as the person sees it"),
            ("textarea#wm", "The person adds what matters to them now")])
        pg.fill("textarea#wm", "I want to be able to sit in the garden every afternoon, and for my daughter to be told before any change to my tablets.")
        pg.click("button:has-text('Share with my care team')"); pg.wait_for_load_state("networkidle")
        cap(pg, "patient_view_saved", spots=[(".flash", "Shared with the care team")])
        time.sleep(1.2)
        cap(pg, "patient_voice", f"{APP}/patients/{PID}", at="#plan", spots=[
            (".patient-voice blockquote", "The person's own words arrive in the plan"),
            ("button:has-text('Adopt into the plan')", "Adopt, and the plan is republished")])

        # 9. Terminology
        cap(pg, "term_lookup", f"{TERM}/?code=59621000", spots=[
            ("text=Essential hypertension >> nth=0", "Concept and its display"),
            ("text=/[Aa]ncestors/ >> nth=0", "Ancestors in the hierarchy"),
            ("text=CVD >> nth=0", "Priority group by value set membership")])
        cap(pg, "term_hierarchy", f"{TERM}/hierarchy", spots=[("h1", "Illustrative SNOMED CT subset, single parent")])
        cap(pg, "term_map", f"{TERM}/conceptmap/riverside-general-to-snomed", spots=[
            ("text=RGH-DX-0457", "Local frailty code mapped to SNOMED CT"),
            ("text=/unmatched/i >> nth=0", "Explicitly unmatched codes")])
        cap(pg, "term_valueset", f"{TERM}/valueset/condition-group-mental-health", spots=[
            ("h2:has-text('Definition')", "Defined by rule: is-a mental disorder, excluding dementia"),
            ("h2:has-text('Expansion')", "The codes the rule expands to today")])

        # 10. Events
        cap(pg, "spr_event", f"{SPR}/", at="text=Simulate a hospital event", spots=[
            ("select[name=nhs]", "Choose someone on the caseload"),
            ("select[name=event], input[name=event]", "Admission or discharge")])
        r = httpx.post(f"{SPR}/console/hospital-event", data={"nhs": NHS, "event": "admission", "reason": "Fall with suspected hip fracture"})
        time.sleep(2)
        cap(pg, "events_console", f"{EV}/", spots=[("h1", "Event notification service"),
                                                  ("text=hospital-admission >> nth=0", "Event in a CloudEvents envelope"),
                                                  ("h2:has-text('Subscriptions')", "Approved subscriptions and their filter criteria")])
        pg.locator("summary:has-text('As delivered')").first.click()
        cap(pg, "events_detail", at="h2:has-text('Recent events')", spots=[
            ("h2:has-text('Recent events')", "Each event as published"),
            ("details[open] pre", "The payload as the subscriber receives it"), ("text=Filtering used for matching", "Filtering object, used for matching then removed"),
            ("text=/delivered|attempt/i >> nth=0", "Delivery log")])
        cap(pg, "app_events", f"{APP}/events", spots=[("h2:has-text('Subscription')", "The app's subscription"),
                                                      ("tbody tr >> nth=0", "Event received and turned into action")])
        cap(pg, "admission_task", f"{APP}/patients/{PID}", at="#tasks", spots=[
            ("#tasks >> text=/admi/i >> nth=0", "Task for the lead professional")])
        httpx.post(f"{SPR}/console/hospital-event", data={"nhs": NHS, "event": "discharge", "reason": ""})
        time.sleep(1.5)

        # 11. Catalogue
        httpx.post(f"{CAT}/recheck", follow_redirects=True, timeout=60)
        cap(pg, "cat_home", f"{CAT}/", spots=[("h1", "Registry overview"), ("text=/[Dd]ecision contexts/ >> nth=0", "Decision contexts at a glance")])
        cap(pg, "cat_concepts", f"{CAT}/concepts", at="text=Frailty status >> nth=0", spots=[
            ("text=Frailty status >> nth=0", "One concept, several representations")])
        cap(pg, "cat_element", f"{CAT}/elements/NHC-DE-0015", spots=[
            ("text=Superseded >> nth=0", "Registration status: superseded"),
            ("text=/eFI2/ >> nth=0", "Its successor"),
            ("h2:has-text('Meaning')", "Meaning, separate from representation")])
        cap(pg, "cat_bindings", at="h2:has-text('Implementations and conformance')", spots=[
            ("h2:has-text('Implementations and conformance')", "Where it is implemented, with fidelity and conformance"),
            ("h2:has-text('Decisions that rely')", "Decisions that depend on it")])
        cap(pg, "cat_alignment", f"{CAT}/alignment?shared=1", spots=[("h1", "Data elements against systems"),
                                                                   ("text=/[Ll]ossy|[Aa]pproximate/ >> nth=0", "Fidelity of each binding")])
        cap(pg, "cat_context", f"{CAT}/contexts/NHC-DC-09", spots=[("h1", "A decision, not a dataset"),
                                                                   ("text=/R1/ >> nth=0", "Requirements measured against live data")])
        cap(pg, "cat_conformance", f"{CAT}/conformance", spots=[("h1", "Conformance against running systems"),
                                                               ("button:has-text('Re-run checks')", "Re-run on demand"),
                                                               ("h2:has-text('schema coverage')", "Every database column described, or reported")])
        cap(pg, "cat_issues", f"{CAT}/issues", spots=[("h1", "Authored and detected issues")])
        cap(pg, "cat_exports", f"{CAT}/exports", spots=[("text=/Sparx/ >> nth=0", "CSV for import into Sparx EA")])
        b.close()
    json.dump({"nhs": NHS, "pid": PID, "shots": MANIFEST}, open(os.path.join(HERE, "manifest.json"), "w"), indent=1)

main()
