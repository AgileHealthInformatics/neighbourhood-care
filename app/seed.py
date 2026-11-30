"""Synthetic seed data for a fictional neighbourhood.

All people, organisations and addresses are invented. NHS numbers are drawn
from the 999 test range and pass the Modulus 11 check. Dates are generated
relative to today so the demonstration always looks current.
"""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .services import cohorts, is_complex, risk, synthetic_nhs_number

# SNOMED CT concepts (International / UK edition) used for conditions.
CONDITIONS = {
    "t2dm": ("44054006", "Type 2 diabetes mellitus", "Diabetes"),
    "copd": ("13645005", "Chronic obstructive pulmonary disease", "COPD"),
    "hf": ("84114007", "Heart failure", "CVD"),
    "af": ("49436004", "Atrial fibrillation", "CVD"),
    "htn": ("38341003", "Hypertensive disorder", "CVD"),
    "ihd": ("414545008", "Ischaemic heart disease", "CVD"),
    "stroke": ("230690007", "Cerebrovascular accident", "CVD"),
    "dementia": ("52448006", "Dementia", "Dementia"),
    "alz": ("26929004", "Alzheimer's disease", "Dementia"),
    "dep": ("35489007", "Depressive disorder", "Mental health"),
    "scz": ("58214004", "Schizophrenia", "Mental health"),
    "ckd": ("709044004", "Chronic kidney disease", "Other"),
    "oa": ("396275006", "Osteoarthritis", "Other"),
    "pd": ("49049000", "Parkinson's disease", "Other"),
}

TEAMS = [
    # key, name, short, type, organisation, sector
    ("rmg", "Riverside Medical Group", "RMG", "GP practice", "Riverside Medical Group", "General practice"),
    ("elm", "Elm Tree Surgery", "ELM", "GP practice", "Elm Tree Surgery", "General practice"),
    ("spoa", "Neighbourhood Single Point of Access", "SPoA", "Care co-ordination hub", "Riverside Community Health", "NHS community"),
    ("dn", "Riverside Community Nursing", "CN", "Community nursing", "Riverside Community Health", "NHS community"),
    ("frail", "Frailty and Therapies Team", "FRT", "Frailty and therapies", "Riverside Community Health", "NHS community"),
    ("cmht", "Community Mental Health Team", "CMHT", "Community mental health", "Riverside Mental Health Partnership", "NHS mental health"),
    ("asc", "Adult Social Care, Riverside Locality", "ASC", "Adult social care", "Riverside Borough Council", "Local authority"),
    ("pall", "Hospice at Home", "HAH", "Specialist palliative care", "St Brigid's Hospice", "VCSE"),
    ("sp", "Social Prescribing and Wellbeing", "SPW", "Social prescribing", "Riverside Community Voluntary Service", "VCSE"),
    ("pharm", "Canal Street Pharmacy", "PHARM", "Community pharmacy", "Canal Street Pharmacy", "Community pharmacy"),
]

PRACTITIONERS = {
    "rmg": [("Dr Helen Achebe", "GP partner"), ("Sam Lowther", "Care co-ordinator")],
    "elm": [("Dr Marcus Feld", "GP"), ("Nadia Rahman", "Practice nurse")],
    "spoa": [("Jo Pennington", "Neighbourhood care co-ordinator"), ("Ravi Mistry", "Clinical triage lead")],
    "dn": [("Claire Douglas", "District nursing sister"), ("Femi Adeyemi", "Community staff nurse")],
    "frail": [("Dr Anna Kowal", "Community geriatrician"), ("Tom Bright", "Occupational therapist"), ("Leah Ortiz", "Physiotherapist")],
    "cmht": [("Grace Mensah", "Community psychiatric nurse"), ("Dr Owen Price", "Consultant psychiatrist")],
    "asc": [("Karen Whitlock", "Social worker"), ("Imran Qureshi", "Reablement lead")],
    "pall": [("Siobhan Byrne", "Palliative clinical nurse specialist")],
    "sp": [("Dee Harper", "Social prescribing link worker")],
    "pharm": [("Priya Desai", "Community pharmacist")],
}

FEMALE = ["Margaret", "Joan", "Patricia", "Aisha", "Bronwen", "Grace", "Sunita", "Eileen", "Dorothy",
          "Fatima", "Maureen", "Hannah", "Irene", "Kathleen", "Yvonne"]
MALE = ["Arthur", "Kenneth", "Derek", "Rajesh", "Tomasz", "Winston", "George", "Brian", "Mohammed",
        "Alan", "Desmond", "Callum", "Peter", "Ibrahim", "Leon", "Frank"]
FAMILY = ["Thompson", "Okafor", "Patel", "Hughes", "Kowalski", "Begum", "Clarke", "Evans", "Murphy",
          "Ahmed", "Robinson", "Williams", "Shah", "Campbell", "Bennett", "Nowak", "Ali", "Edwards",
          "Green", "Walker", "Morgan", "Singh", "Fletcher", "Price", "Doyle", "Baptiste"]
STREETS = ["Mill Lane", "Riverside Road", "Station Street", "Elm Grove", "Canal View", "Church Walk",
           "Orchard Close", "Victoria Terrace", "Foundry Row", "Larch Avenue"]
CARE_HOME = "Willowbank Care Home, 14 Orchard Close, Riverside"

WHAT_MATTERS = {
    "eol": ["To be at home with my family when the time comes, not in hospital",
            "To stay comfortable and see my grandson's wedding in the spring",
            "For my wife to have support so she is not doing it all on her own"],
    "carehome": ["To feel settled and to have visitors from my church",
                 "To keep walking to the garden every day with help",
                 "To have my music on and people who know my routine"],
    "frail": ["To stay in my own home with my dog, Bert",
              "To get to the Thursday lunch club again",
              "Not to have another fall and end up back in hospital",
              "To keep doing my own shopping and stay independent"],
    "ltc": ["To manage my breathing well enough to keep my allotment",
            "To understand my medicines and take fewer of them",
            "To keep working part-time for as long as I can",
            "To avoid going back into hospital this winter"],
    "mh": ["To keep my flat and stay well enough to volunteer at the food bank",
           "To have one person I can call when things start to slip"],
}

GOALS = {
    "eol": [("Advance care plan and ReSPECT form completed and shared", "pall"),
            ("Anticipatory medicines in place at home", "dn"),
            ("Carer's assessment offered to family", "asc")],
    "carehome": [("Monthly multidisciplinary review in the care home", "dn"),
                 ("Structured medication review completed", "pharm"),
                 ("Falls risk assessment and mobility plan", "frail")],
    "frail": [("Home falls hazard assessment", "frail"),
              ("Strength and balance programme for 12 weeks", "frail"),
              ("Connect to lunch club and befriending", "sp"),
              ("Package of care reviewed", "asc")],
    "ltc": [("All eight diabetes care processes completed", "practice"),
            ("COPD self-management and rescue pack plan agreed", "practice"),
            ("Structured medication review completed", "pharm"),
            ("Pulmonary rehabilitation referral", "frail")],
    "mh": [("Physical health check for severe mental illness completed", "practice"),
           ("Crisis and relapse prevention plan shared with GP", "cmht"),
           ("Support with benefits and housing", "sp")],
}

ARCHETYPES = [
    # (weight, key)
    (5, "carehome"), (5, "eol"), (9, "frail_severe"), (8, "frail_mod"), (10, "mltc"),
    (3, "smi"), (6, "low"),
]


def _pick_archetype(rng: random.Random) -> str:
    total = sum(w for w, _ in ARCHETYPES)
    n = rng.uniform(0, total)
    for w, k in ARCHETYPES:
        if n < w:
            return k
        n -= w
    return ARCHETYPES[-1][1]


def seed(db: Session, n_patients: int = 44, rng_seed: int = 20260317) -> None:
    if db.scalar(select(func.count(m.Patient.id))):
        return
    rng = random.Random(rng_seed)
    today = date.today()

    nb = m.Neighbourhood(name="Riverside Neighbourhood", code="RVN01", population=52400,
                         contract_model="Single neighbourhood provider (SNP), population c. 50,000")
    db.add(nb)
    db.flush()

    teams: dict[str, m.CareTeam] = {}
    for key, name, short, ttype, org, sector in TEAMS:
        t = m.CareTeam(name=name, short_name=short, team_type=ttype, organisation=org,
                       sector=sector, neighbourhood_id=nb.id)
        db.add(t)
        teams[key] = t
    db.flush()

    staff: dict[str, list[m.Practitioner]] = {}
    for key, people in PRACTITIONERS.items():
        staff[key] = []
        for name, role in people:
            p = m.Practitioner(name=name, role=role, team_id=teams[key].id)
            db.add(p)
            staff[key].append(p)
    db.flush()

    used_numbers: set[str] = set()
    used_names: set[tuple[str, str]] = set()
    patients: list[tuple[m.Patient, str, str]] = []

    for i in range(n_patients):
        arche = _pick_archetype(rng)
        sex = rng.choice(["Female", "Male"])
        while True:
            given = rng.choice(FEMALE if sex == "Female" else MALE)
            family = rng.choice(FAMILY)
            if (given, family) not in used_names:
                used_names.add((given, family))
                break

        if arche == "smi":
            age_years = rng.randint(34, 62)
        elif arche == "low":
            age_years = rng.randint(55, 74)
        elif arche == "mltc":
            age_years = rng.randint(58, 84)
        else:
            age_years = rng.randint(76, 96)
        dob = today - timedelta(days=age_years * 365 + rng.randint(0, 364))

        practice_key = rng.choice(["rmg", "elm"])
        p = m.Patient(
            nhs_number=synthetic_nhs_number(rng, used_numbers),
            given_name=given, family_name=family, date_of_birth=dob, sex=sex,
            neighbourhood_id=nb.id, registered_practice_id=teams[practice_key].id,
            phone=f"01632 {rng.randint(100000, 999999)}",  # Ofcom drama range
            consent_to_share=rng.random() > 0.1,
        )
        conds: list[str] = []
        if arche == "carehome":
            p.care_home, p.efi_category, p.cfs_score = True, "Severe", rng.choice([7, 7, 8])
            p.living_situation = "Care home"
            conds = [rng.choice(["dementia", "alz"]), rng.choice(["htn", "af", "stroke"])] + rng.sample(["ckd", "oa", "t2dm"], 1)
            p.nel_admissions_12m = rng.choice([0, 1, 1, 2])
            theme = "carehome"
        elif arche == "eol":
            p.end_of_life, p.housebound = True, True
            p.efi_category, p.cfs_score = rng.choice(["Moderate", "Severe"]), rng.choice([7, 8])
            p.living_situation = rng.choice(["Lives with family", "Lives with partner"])
            conds = [rng.choice(["hf", "copd"]), rng.choice(["ckd", "af", "t2dm"])]
            p.nel_admissions_12m = rng.choice([1, 2, 3])
            theme = "eol"
        elif arche == "frail_severe":
            p.efi_category, p.cfs_score = "Severe", rng.choice([6, 7])
            p.housebound = rng.random() < 0.6
            p.living_situation = rng.choice(["Lives alone", "Lives alone", "Lives with partner"])
            conds = rng.sample(["htn", "af", "oa", "ckd", "t2dm", "copd", "pd", "dep"], 3)
            p.nel_admissions_12m = rng.choice([0, 1, 2, 2, 3])
            theme = "frail"
        elif arche == "frail_mod":
            p.efi_category, p.cfs_score = "Moderate", rng.choice([5, 6])
            p.housebound = rng.random() < 0.25
            p.living_situation = rng.choice(["Lives alone", "Lives with partner", "Lives with family"])
            conds = rng.sample(["htn", "oa", "ckd", "t2dm", "ihd", "dep"], 2)
            p.nel_admissions_12m = rng.choice([0, 0, 1])
            theme = "frail"
        elif arche == "mltc":
            p.efi_category, p.cfs_score = rng.choice(["Mild", "Mild", "Moderate"]), rng.choice([4, 5])
            p.living_situation = rng.choice(["Lives with partner", "Lives alone", "Lives with family"])
            conds = ["t2dm"] + rng.sample(["copd", "ihd", "htn", "hf", "ckd", "dep"], rng.choice([2, 3]))
            p.nel_admissions_12m = rng.choice([0, 0, 1, 2])
            theme = "ltc"
        elif arche == "smi":
            p.efi_category, p.cfs_score = "Fit", None
            p.living_situation = rng.choice(["Lives alone", "Supported housing"])
            conds = ["scz"] + rng.sample(["t2dm", "copd", "htn"], 1)
            p.nel_admissions_12m = rng.choice([0, 1])
            p.consent_to_share = rng.random() > 0.5
            theme = "mh"
        else:
            p.efi_category, p.cfs_score = rng.choice(["Fit", "Mild"]), rng.choice([2, 3, None])
            p.living_situation = rng.choice(["Lives with partner", "Lives with family"])
            conds = rng.sample(["htn", "t2dm", "oa"], 1)
            theme = "ltc"

        p.address = CARE_HOME if p.care_home else f"{rng.randint(1, 140)} {rng.choice(STREETS)}, Riverside"
        p.postcode = f"RV{rng.randint(1, 4)} {rng.randint(1, 9)}{rng.choice('ABDEFGHJLNPQRSTUWXY')}{rng.choice('ABDEFGHJLNPQRSTUWXY')}"
        for c in dict.fromkeys(conds):
            code, display, cat = CONDITIONS[c]
            p.conditions.append(m.Condition(snomed_code=code, display=display, category=cat,
                                            onset_date=today - timedelta(days=rng.randint(200, 6000))))
        db.add(p)
        patients.append((p, practice_key, theme))
    db.flush()

    # --- care team involvements and lead professional
    def involve(p, key, role="Contributing", reason=""):
        p.involvements.append(m.TeamInvolvement(team_id=teams[key].id, role=role, reason=reason,
                                                start_date=today - timedelta(days=rng.randint(10, 400))))

    for p, practice_key, theme in patients:
        lead_key = practice_key
        involve(p, practice_key, "Registered GP", "Registered practice")
        cats = {c.category for c in p.conditions}
        if p.end_of_life:
            involve(p, "pall", "Lead", "End of life care")
            involve(p, "dn", reason="Symptom management and anticipatory medicines")
            lead_key = "pall"
        if p.care_home:
            involve(p, "dn", "Lead", "Enhanced health in care homes")
            involve(p, "frail", reason="Comprehensive geriatric assessment")
            involve(p, "asc", reason="Funded care home placement review")
            lead_key = "dn"
        elif p.efi_category == "Severe":
            involve(p, "frail", "Lead", "Severe frailty: comprehensive geriatric assessment")
            lead_key = "frail"
            if p.housebound and not p.end_of_life:
                involve(p, "dn", reason="Housebound: chronic disease and wound care")
        elif p.efi_category == "Moderate" and rng.random() < 0.5:
            involve(p, "frail", reason="Moderate frailty: strength and balance")
        if "Mental health" in cats and theme == "mh":
            involve(p, "cmht", "Lead", "Severe mental illness: care programme")
            lead_key = "cmht"
        if "Dementia" in cats and not p.care_home:
            involve(p, "cmht", reason="Memory service follow-up")
        if p.living_situation == "Lives alone" and theme in ("frail", "ltc") and rng.random() < 0.6:
            involve(p, "sp", reason="Loneliness and social isolation")
        if p.living_situation == "Lives alone" and p.efi_category == "Severe" and rng.random() < 0.6:
            involve(p, "asc", reason="Care Act assessment and package of care")
        if len(p.conditions) >= 3 and rng.random() < 0.5:
            involve(p, "pharm", reason="Structured medication review (polypharmacy)")
        p.lead_practitioner_id = rng.choice(staff[lead_key]).id
    db.flush()

    # --- personalised care and support plans
    for p, practice_key, theme in patients:
        if not is_complex(p) and rng.random() > 0.15:
            continue
        if is_complex(p) and rng.random() < 0.18:
            continue  # deliberately leave a gap against the 95% ambition
        status = rng.choices(["Agreed", "Draft"], [5, 1])[0]
        agreed = today - timedelta(days=rng.randint(20, 300)) if status == "Agreed" else None
        review = (agreed + timedelta(days=rng.choice([90, 180, 180, 365]))) if agreed else today + timedelta(days=30)
        cp = m.CarePlan(
            patient_id=p.id, status=status, agreed_date=agreed, review_date=review,
            what_matters=rng.choice(WHAT_MATTERS["eol" if p.end_of_life else theme]),
            advance_care_plan=p.end_of_life or (p.care_home and rng.random() < 0.7),
            respect_form=p.end_of_life and rng.random() < 0.8 or p.care_home and rng.random() < 0.5,
            preferred_place_of_death=(rng.choice(["Home", "Home", "Hospice", "Care home"]) if p.end_of_life
                                      else "Care home" if p.care_home and rng.random() < 0.5 else None),
            updated_by_id=p.lead_practitioner_id,
            # Drafts were last edited yesterday: a time later today would sit in the future before 10:30.
            updated_at=datetime.combine(agreed or today - timedelta(days=1), time(10, 30)),
        )
        goal_theme = "eol" if p.end_of_life else theme
        codes = {c.display for c in p.conditions}
        pool = [g for g in GOALS[goal_theme]
                if not (("diabetes" in g[0].lower() and "Type 2 diabetes mellitus" not in codes)
                        or (("COPD" in g[0] or "Pulmonary" in g[0]) and "Chronic obstructive pulmonary disease" not in codes))]
        if goal_theme == "ltc" and len(pool) < 2:
            pool.append(("Blood pressure and cholesterol reviewed against targets", "practice"))
        for desc, owner in rng.sample(pool, min(len(pool), rng.choice([2, 3]))):
            owner_key = practice_key if owner == "practice" else owner
            cp.goals.append(m.CarePlanGoal(
                description=desc, owner_team_id=teams[owner_key].id,
                target_date=today + timedelta(days=rng.randint(-20, 120)),
                status=rng.choice(["Not started", "In progress", "In progress", "Achieved"]),
            ))
        db.add(cp)
    db.flush()

    # --- referrals through the single point of access
    referral_reasons = {
        "frail": "Two falls in the past month. Please assess for strength and balance and home hazards.",
        "dn": "Leg ulcer not healing, now housebound. Request wound assessment and weekly dressings.",
        "asc": "Carer reports not coping. Request Care Act assessment and respite options.",
        "pall": "Rapid decline over six weeks, GP feels patient is in last months of life. Please assess.",
        "sp": "Lives alone since bereavement, low mood and not leaving the house. Request link worker support.",
        "pharm": "Eleven regular medicines and recent dizziness. Request structured medication review.",
        "cmht": "Increasing confusion and distress in the evenings. Request memory and behaviour review.",
    }
    candidates = [x for x in patients if risk(x[0]).tier != "Low"]
    rng.shuffle(candidates)
    for idx, (p, practice_key, theme) in enumerate(candidates[:18]):
        involved = {inv.team_id for inv in p.involvements}
        cats = {c.category for c in p.conditions}
        def fits(k):
            if k == "pall":
                return p.efi_category == "Severe" or any(c.display == "Heart failure" for c in p.conditions)
            if k == "cmht":
                return "Dementia" in cats
            if k == "pharm":
                return len(p.conditions) >= 3
            if k == "dn":
                return p.housebound or p.efi_category == "Severe"
            return True
        options = [k for k in referral_reasons if teams[k].id not in involved and fits(k)]
        if not options:
            continue
        to_key = rng.choice(options)
        from_key = rng.choice([practice_key, "spoa", "spoa"])
        status = rng.choices(["Pending", "Accepted", "Declined", "Completed"], [5, 3, 1, 1])[0]
        created = datetime.now() - timedelta(days=rng.randint(0, 20), hours=rng.randint(1, 8))
        r = m.Referral(
            patient_id=p.id, from_team_id=teams[from_key].id, to_team_id=teams[to_key].id,
            urgency=rng.choices(["Routine", "Soon", "Urgent"], [5, 3, 1])[0],
            reason=referral_reasons[to_key], status=status, created_at=created.replace(microsecond=0),
            created_by_id=rng.choice(staff[from_key]).id,
        )
        if status != "Pending":
            r.responded_at = (created + timedelta(days=rng.randint(1, 3))).replace(microsecond=0)
            r.response_note = {"Accepted": "Accepted. First visit booked.",
                               "Declined": "Does not meet criteria at present. Signposted to community falls class.",
                               "Completed": "Assessment completed and plan shared."}[status]
            if status in ("Accepted", "Completed"):
                p.involvements.append(m.TeamInvolvement(
                    team_id=teams[to_key].id, role="Contributing", reason=f"Referral: {referral_reasons[to_key][:60]}",
                    start_date=r.responded_at.date(), status="Active" if status == "Accepted" else "Discharged",
                    end_date=None if status == "Accepted" else r.responded_at.date() + timedelta(days=14)))
        db.add(r)
    db.flush()

    # --- tasks
    task_templates = [
        ("Review medication following discharge letter", "practice"),
        ("Book care home ward round slot", "dn"),
        ("Complete home falls hazard assessment", "frail"),
        ("Arrange carer's assessment", "asc"),
        ("Phone patient to check new inhaler technique", "pharm"),
        ("Share updated ReSPECT form with out of hours service", "pall"),
        ("Follow up lunch club referral", "sp"),
        ("Annual SMI physical health check", "practice"),
        ("Update care plan after MDT discussion", "spoa"),
        ("Order pressure-relieving mattress", "dn"),
    ]
    def task_fits(p, theme, title):
        names = {c.display for c in p.conditions}
        involved = {i.team.short_name for i in p.involvements if i.status == "Active"}
        rules = {
            "Book care home ward round slot": p.care_home,
            "Phone patient to check new inhaler technique": "Chronic obstructive pulmonary disease" in names,
            "Share updated ReSPECT form with out of hours service": p.end_of_life,
            "Annual SMI physical health check": theme == "mh",
            "Order pressure-relieving mattress": p.end_of_life or p.care_home or p.housebound,
            "Follow up lunch club referral": "SPW" in involved,
            "Arrange carer's assessment": p.living_situation != "Lives alone" and (p.end_of_life or p.efi_category == "Severe"),
            "Complete home falls hazard assessment": p.efi_category in ("Moderate", "Severe") and not p.care_home,
        }
        return rules.get(title, True)

    for p, practice_key, theme in patients:
        if risk(p).tier == "Low" or rng.random() < 0.35:
            continue
        eligible = [t for t in task_templates if task_fits(p, theme, t[0])]
        for title, key in rng.sample(eligible, min(len(eligible), rng.choice([1, 1, 2]))):
            k = practice_key if key == "practice" else key
            open_ = rng.random() < 0.78
            db.add(m.Task(
                patient_id=p.id, title=title, team_id=teams[k].id,
                assignee_id=rng.choice(staff[k]).id if rng.random() < 0.6 else None,
                due_date=today + timedelta(days=rng.randint(-9, 21)),
                status="Open" if open_ else "Done", source=rng.choice(["Manual", "MDT", "Referral"]),
                created_by_id=rng.choice(staff["spoa"] + staff[practice_key]).id,
                created_at=datetime.now().replace(microsecond=0) - timedelta(days=rng.randint(1, 25)),
            ))
    db.flush()

    # --- contacts (timeline)
    contact_text = {
        "General practice": ["Telephone review. Breathing stable, rescue pack not used. Reminded about flu vaccine.",
                             "Reviewed blood results. eGFR stable. Continue current plan."],
        "NHS community": ["Home visit. Dressing changed, wound reducing in size. Next visit in 7 days.",
                          "Mobility assessment completed. Walking frame provided. Grab rails requested.",
                          "Care home visit. Weight stable, eating well. No new concerns from staff."],
        "NHS mental health": ["Depot administered. Mood settled. Discussed volunteering plans.",
                              "Visit with daughter present. Evening agitation improving with routine changes."],
        "Local authority": ["Care Act assessment completed. Package of care increased to three calls a day.",
                            "Spoke with daughter about respite options. Information pack sent."],
        "VCSE": ["Met at home. Keen to try the Thursday lunch club. Transport arranged.",
                 "Hospice nurse visit. Pain controlled. Family understand anticipatory medicines."],
        "Community pharmacy": ["Structured medication review. Two medicines stopped with GP agreement.",
                               "New medicine service follow-up call. Taking as prescribed."],
    }
    def contact_for(team, p, theme):
        t = team.short_name
        if t in ("RMG", "ELM"):
            return contact_text["General practice"]
        if t == "CN":
            return ["Care home visit. Weight stable, eating well. No new concerns from staff."] if p.care_home else \
                   ["Home visit. Dressing changed, wound reducing in size. Next visit in 7 days.",
                    "Home visit. Bloods taken, oedema reduced. Reviewed anticipatory medicines." if p.end_of_life else
                    "Home visit. Pressure areas intact. Carer confident with repositioning."]
        if t == "FRT":
            return ["Mobility assessment completed. Walking frame provided. Grab rails requested.",
                    "Comprehensive geriatric assessment started. Medicines and falls history reviewed."]
        if t == "CMHT":
            return [contact_text["NHS mental health"][0]] if theme == "mh" else [contact_text["NHS mental health"][1]]
        if t == "ASC":
            return contact_text["Local authority"]
        if t == "HAH":
            return ["Hospice nurse visit. Pain controlled. Family understand anticipatory medicines.",
                    "Discussed preferences for end of life care with patient and family."]
        if t == "SPW":
            return ["Met at home. Keen to try the Thursday lunch club. Transport arranged.",
                    "Phone call. Attended befriending session and enjoyed it. Second visit booked."]
        if t == "PHARM":
            return contact_text["Community pharmacy"]
        return ["Telephone contact. No new concerns."]

    ctypes = {"GP practice": "Telephone", "Community nursing": "Home visit", "Care home": "Care home visit"}
    for p, practice_key, theme in patients:
        active = [inv for inv in p.involvements if inv.status == "Active"]
        for inv in rng.sample(active, min(len(active), rng.choice([1, 2, 3]))):
            team = db.get(m.CareTeam, inv.team_id)
            who = rng.choice(team.practitioners)
            ctype = "Care home visit" if p.care_home and team.team_type != "GP practice" else \
                ctypes.get(team.team_type, rng.choice(["Home visit", "Telephone", "Clinic"]))
            db.add(m.Contact(
                patient_id=p.id, practitioner_id=who.id, contact_type=ctype,
                occurred_at=(datetime.now() - timedelta(days=rng.randint(0, 45), hours=rng.randint(0, 9))).replace(microsecond=0),
                summary=rng.choice(contact_for(team, p, theme)),
            ))
    db.flush()

    # --- MDT meetings: one held last week, one planned for next week
    ranked = sorted((x[0] for x in patients), key=lambda q: risk(q).score, reverse=True)
    last_week = datetime.combine(today - timedelta(days=7), time(13, 0))
    days_to_tuesday = (1 - today.weekday()) % 7 or 7
    next_week = datetime.combine(today + timedelta(days=days_to_tuesday), time(13, 0))
    held = m.MDTMeeting(neighbourhood_id=nb.id, title="Riverside INT weekly MDT",
                        scheduled_for=last_week, location="Riverside Health Centre, Room 2 and Teams", status="Held")
    planned = m.MDTMeeting(neighbourhood_id=nb.id, title="Riverside INT weekly MDT",
                           scheduled_for=next_week, location="Riverside Health Centre, Room 2 and Teams", status="Planned")
    db.add_all([held, planned])
    db.flush()
    outcomes = [
        ("Agreed patient is likely in last year of life. GP to discuss advance care planning.",
         "Added to end of life register. Hospice at Home referral."),
        ("Recurrent falls and carer strain. Daughter now working full-time.",
         "Increase package of care. Frailty team to complete CGA within two weeks."),
        ("Two admissions with exacerbation in three months.",
         "Rescue pack and self-management plan refreshed. Pulmonary rehab referral."),
        ("Polypharmacy with 12 medicines, recent dizziness.",
         "Pharmacist to complete SMR before next MDT."),
    ]
    for q, (disc, out) in zip(ranked[:4], outcomes):
        db.add(m.MDTCase(meeting_id=held.id, patient_id=q.id, reason="High risk: weekly case review",
                         discussion=disc, outcome=out, status="Discussed"))
    for q in ranked[4:9]:
        db.add(m.MDTCase(meeting_id=planned.id, patient_id=q.id,
                         reason=f"Risk tier {risk(q).tier.lower()}: {', '.join(cohorts(q)) or 'review'}",
                         status="Listed"))

    db.add(m.AuditEvent(action="Synthetic data loaded", detail=f"{len(patients)} synthetic patients created"))
    db.commit()
