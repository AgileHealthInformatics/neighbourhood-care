"""Neighbourhood Care Coordinator: proof of concept web application."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from . import events_client, spr_client
from . import reconciliation as recon
from .db import Base, SessionLocal, engine, get_db
from .fhir import patient_bundle
from .seed import CONDITIONS, seed
from .services import (CARE_PLAN_TARGET, COHORTS, TIERS, access_basis, age, assessment_currency, audit, care_plan_state,
                       cohorts, condition_groups, format_nhs, is_complex, is_valid_nhs_number, risk)

BASE = Path(__file__).parent


def _upgrade_schema() -> None:
    """Add columns introduced after a database was first created.

    create_all() makes missing tables but never alters existing ones, so a database
    volume from an earlier version would otherwise fail on the SPR columns.
    """
    from sqlalchemy import inspect, text
    additions = {
        "care_plan": {"spr_version": "INTEGER", "spr_published_at": "TIMESTAMP"},
        "condition": {"reconciliation_id": "INTEGER", "terminology_release": "VARCHAR(20)"},
        "task": {"acknowledged_at": "TIMESTAMP", "acknowledged_by_id": "INTEGER", "completed_at": "TIMESTAMP",
                 "outcome": "TEXT DEFAULT ''"},
        "event_inbox": {"task_id": "INTEGER", "assigned_at": "TIMESTAMP", "escalated_at": "TIMESTAMP"},
    }
    insp = inspect(engine)
    with engine.begin() as conn:
        for table, cols in additions.items():
            existing = {c["name"] for c in insp.get_columns(table)}
            for name, sqltype in cols.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {sqltype}"))
        # Events received by an earlier version were marked 'Actioned' when a task was created: that is assignment.
        conn.execute(text("UPDATE event_inbox SET status = 'Assigned' WHERE status = 'Actioned'"))


RECONCILE_INTERVAL = float(os.getenv("RECONCILE_INTERVAL", "20"))
RESILIENCE: dict = {"terminology": None, "release": None, "last_run": None, "last_result": None}


def resilience_tick() -> dict:
    """Probe the terminology service; after recovery or a release change, reassess reconciliations. Also escalate
    event tasks not acknowledged in time. Runs in a background thread and can be triggered on demand."""
    from terminology import client as terminology
    probe = terminology.probe()
    prev_state, prev_release = RESILIENCE["terminology"], RESILIENCE["release"]
    RESILIENCE.update(terminology=probe.get("state"), release=probe.get("release"), last_run=datetime.now().replace(microsecond=0))
    with SessionLocal() as db:
        if probe.get("state") in ("AVAILABLE", "IN_PROCESS"):
            recovered = prev_state not in (None, "AVAILABLE", "IN_PROCESS")
            changed_release = prev_release is not None and probe.get("release") != prev_release
            pending = db.scalar(select(m.ConditionReconciliation.id).where(
                m.ConditionReconciliation.status.in_(("Pending reconciliation", "Ready for review")))) is not None
            adopted = db.scalar(select(m.ConditionReconciliation.id).where(
                m.ConditionReconciliation.status == "Adopted")) is not None
            if recovered or changed_release or pending or adopted:
                result = recon.reassess_all(db)
                result["trigger"] = ("recovery" if recovered else "release change" if changed_release else "scheduled")
                RESILIENCE["last_result"] = result
                if result["changed"] or result["flagged_for_reassessment"] or recovered or changed_release:
                    audit(db, None, "Reconciliations reassessed", detail=f"{result}")
        escalate_overdue(db)
        db.commit()
    return RESILIENCE


def _resilience_loop() -> None:
    import time
    while True:
        time.sleep(RECONCILE_INTERVAL)
        try:
            resilience_tick()
        except Exception as exc:  # the loop must survive any single failure
            RESILIENCE["last_result"] = {"error": f"{exc.__class__.__name__}: {exc}"}


ESCALATE_AFTER = timedelta(hours=float(os.getenv("EVENT_ACK_HOURS", "24")))


def escalate_overdue(db: Session) -> int:
    """Events whose task was not acknowledged within the agreed time are escalated (visible on the Events page)."""
    n = 0
    for e in db.scalars(select(m.EventInbox).where(m.EventInbox.status == "Assigned")):
        if e.assigned_at and datetime.now() - e.assigned_at > ESCALATE_AFTER and not (e.task and e.task.acknowledged_at):
            e.status, e.escalated_at = "Escalated", datetime.now().replace(microsecond=0)
            n += 1
    return n


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    _upgrade_schema()
    with SessionLocal() as db:
        seed(db)
        practices = [t.name for t in db.scalars(select(m.CareTeam).where(m.CareTeam.team_type == "GP practice"))]
    import threading
    if events_client.enabled():
        threading.Thread(target=events_client.subscribe, args=(practices,), daemon=True).start()
    if RECONCILE_INTERVAL > 0 and os.getenv("RECONCILE_LOOP", "1") == "1":
        threading.Thread(target=_resilience_loop, daemon=True).start()
    yield


app = FastAPI(
    title="Neighbourhood Care Coordinator (proof of concept)",
    description="Shared caseload, care planning, referrals, tasks and MDT support for integrated "
                "neighbourhood teams. Synthetic data only.",
    version="0.1.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=BASE / "templates")
templates.env.filters["nhs"] = format_nhs
templates.env.filters["d"] = lambda v: v.strftime("%d %b %Y") if v else ""
templates.env.filters["dt"] = lambda v: v.strftime("%d %b %Y, %H:%M") if v else ""
templates.env.globals["recon_policy"] = recon.POLICY_ID
templates.env.globals.update(events_enabled=events_client.enabled, catalogue_url=os.getenv("CATALOGUE_PUBLIC_URL", ""), spr_enabled=spr_client.enabled, spr_public_url=spr_client.SPR_PUBLIC_URL, age=age, risk=risk, cohorts=cohorts, care_plan_state=care_plan_state,
                             condition_groups=condition_groups, today=date.today, COHORTS=COHORTS, TIERS=TIERS)


# --------------------------------------------------------------------------- session helpers

class LoginRequired(Exception):
    pass


@app.exception_handler(LoginRequired)
async def _login_redirect(request: Request, exc: LoginRequired):
    return RedirectResponse("/login", status_code=303)


def current_user(request: Request, db: Session = Depends(get_db)) -> m.Practitioner:
    pid = request.cookies.get("practitioner_id", "")
    user = db.get(m.Practitioner, int(pid)) if pid.isdigit() else None
    if not user:
        raise LoginRequired()
    return user


def render(request: Request, name: str, user: Optional[m.Practitioner], status_code: int = 200, **ctx):
    return templates.TemplateResponse(request, name, {"user": user, "msg": request.query_params.get("msg"), **ctx},
                                      status_code=status_code)


def back(url: str, msg: str = "") -> RedirectResponse:
    """Redirect with a flash message, keeping any #fragment at the end of the URL."""
    if not msg:
        return RedirectResponse(url, status_code=303)
    path, _, fragment = url.partition("#")
    sep = "&" if "?" in path else "?"
    return RedirectResponse(f"{path}{sep}msg={quote(msg)}" + (f"#{fragment}" if fragment else ""), status_code=303)


def parse_date(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def neighbourhood_patients(db: Session, user: m.Practitioner) -> list[m.Patient]:
    return list(db.scalars(select(m.Patient).where(m.Patient.neighbourhood_id == user.team.neighbourhood_id)
                           .order_by(m.Patient.family_name)))


def neighbourhood_teams(db: Session, user: m.Practitioner) -> list[m.CareTeam]:
    return list(db.scalars(select(m.CareTeam).where(m.CareTeam.neighbourhood_id == user.team.neighbourhood_id)
                           .order_by(m.CareTeam.name)))


def get_patient_or_404(db: Session, pid: int) -> m.Patient:
    p = db.get(m.Patient, pid)
    if not p:
        raise HTTPException(404, "Patient not found")
    return p


def require_access(db: Session, user: m.Practitioner, p: m.Patient) -> str:
    basis = access_basis(db, user, p)
    if not basis:
        audit(db, user, "Access denied", p, "No legitimate relationship")
        db.commit()
        raise HTTPException(403, "Restricted record")
    return basis


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    if request.url.path.startswith(("/api", "/fhir", "/events/inbox")):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    with SessionLocal() as db:
        pid = request.cookies.get("practitioner_id", "")
        user = db.get(m.Practitioner, int(pid)) if pid.isdigit() else None
        if user:
            _ = user.team.neighbourhood  # load for the header
        patient_id = request.path_params.get("pid")
        return render(request, "error.html", user, status_code=exc.status_code,
                      code=exc.status_code, detail=exc.detail, patient_id=patient_id)


# --------------------------------------------------------------------------- login

@app.get("/healthz", include_in_schema=False)
def healthz(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"status": "ok"}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    teams = list(db.scalars(select(m.CareTeam).order_by(m.CareTeam.sector, m.CareTeam.name)))
    return render(request, "login.html", None, teams=teams)


@app.post("/login")
def login(practitioner_id: int = Form(...), db: Session = Depends(get_db)):
    user = db.get(m.Practitioner, practitioner_id)
    if not user:
        return back("/login", "Unknown user")
    audit(db, user, "Signed in", detail=f"{user.role}, {user.team.name}")
    db.commit()
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie("practitioner_id", str(user.id), httponly=True, samesite="lax")
    return resp


# --------------------------------------------------------------------------- dashboard

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    today = date.today()
    patients = neighbourhood_patients(db, user)
    complex_ = [p for p in patients if is_complex(p)]
    agreed = [p for p in complex_ if p.care_plan and p.care_plan.status == "Agreed"]
    coverage = round(100 * len(agreed) / len(complex_)) if complex_ else 0
    overdue_reviews = [p for p in patients if care_plan_state(p) == "Review overdue"]
    cohort_counts = {c: sum(1 for p in patients if c in cohorts(p)) for c in COHORTS}
    tier_counts = {t: sum(1 for p in patients if risk(p).tier == t) for t in TIERS}

    teams = neighbourhood_teams(db, user)
    open_tasks = list(db.scalars(select(m.Task).where(m.Task.status == "Open")))
    pending = list(db.scalars(select(m.Referral).where(m.Referral.status == "Pending")))
    workload = []
    for t in teams:
        workload.append({
            "team": t,
            "caseload": sum(1 for p in patients for i in p.involvements if i.team_id == t.id and i.status == "Active"),
            "referrals": sum(1 for r in pending if r.to_team_id == t.id),
            "tasks": sum(1 for k in open_tasks if k.team_id == t.id),
            "overdue": sum(1 for k in open_tasks if k.team_id == t.id and k.due_date and k.due_date < today),
        })
    my_tasks = sorted((k for k in open_tasks if k.team_id == user.team_id),
                      key=lambda k: (k.due_date or date.max))[:8]
    my_referrals = sorted((r for r in pending if r.to_team_id == user.team_id),
                          key=lambda r: ({"Urgent": 0, "Soon": 1, "Routine": 2}[r.urgency], r.created_at))[:6]
    next_mdt = db.scalar(select(m.MDTMeeting).where(m.MDTMeeting.status == "Planned",
                                                    m.MDTMeeting.scheduled_for >= datetime.now() - timedelta(hours=2))
                         .order_by(m.MDTMeeting.scheduled_for))
    published = [p for p in agreed if p.care_plan.spr_version]
    recent_events = list(db.scalars(select(m.EventInbox).where(m.EventInbox.patient_id.is_not(None))
                                    .order_by(m.EventInbox.received_at.desc()).limit(5)))
    no_plan = [p for p in complex_ if care_plan_state(p) in ("None", "Draft")]
    no_plan.sort(key=lambda p: risk(p).score, reverse=True)
    return render(request, "dashboard.html", user, active="dashboard", patients=patients, complex_=complex_,
                  agreed=agreed, coverage=coverage, target=CARE_PLAN_TARGET, overdue_reviews=overdue_reviews,
                  cohort_counts=cohort_counts, tier_counts=tier_counts, workload=workload, my_tasks=my_tasks,
                  my_referrals=my_referrals, next_mdt=next_mdt, no_plan=no_plan[:6], published=published, recent_events=recent_events,
                  basis={p.id: access_basis(db, user, p) for p in patients})


# --------------------------------------------------------------------------- patients

@app.get("/patients", response_class=HTMLResponse)
def patient_list(request: Request, q: str = "", cohort: str = "", tier: str = "", team: str = "",
                 mine: str = "", user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    rows = []
    for p in neighbourhood_patients(db, user):
        basis = access_basis(db, user, p)
        if q:
            needle = q.lower().replace(" ", "")
            if needle not in p.nhs_number and (not basis or needle not in (p.given_name + p.family_name).lower()):
                continue
        if cohort and cohort not in cohorts(p):
            continue
        if tier and risk(p).tier != tier:
            continue
        if team and not any(str(i.team_id) == team and i.status == "Active" for i in p.involvements):
            continue
        if mine == "lead" and p.lead_practitioner_id != user.id:
            continue
        if mine == "team" and not any(i.team_id == user.team_id and i.status == "Active" for i in p.involvements):
            continue
        rows.append((p, basis))
    rows.sort(key=lambda r: risk(r[0]).score, reverse=True)
    return render(request, "patients.html", user, active="patients", rows=rows, teams=neighbourhood_teams(db, user),
                  f={"q": q, "cohort": cohort, "tier": tier, "team": team, "mine": mine})


@app.get("/patients/new", response_class=HTMLResponse)
def patient_new(request: Request, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    practices = [t for t in neighbourhood_teams(db, user) if t.team_type == "GP practice"]
    return render(request, "patient_new.html", user, active="patients", practices=practices)


@app.post("/patients")
def patient_create(given_name: str = Form(...), family_name: str = Form(...), nhs_number: str = Form(...),
                   date_of_birth: str = Form(...), sex: str = Form(...), address: str = Form(""),
                   postcode: str = Form(""), phone: str = Form(""), registered_practice_id: int = Form(...),
                   living_situation: str = Form("Lives with family"), efi_category: str = Form("Fit"),
                   housebound: Optional[str] = Form(None), care_home: Optional[str] = Form(None),
                   end_of_life: Optional[str] = Form(None), consent_to_share: Optional[str] = Form(None),
                   user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    number = nhs_number.replace(" ", "")
    if not is_valid_nhs_number(number):
        return back("/patients/new", "That NHS number fails the Modulus 11 check. Use a 999 test number.")
    if db.scalar(select(m.Patient).where(m.Patient.nhs_number == number)):
        return back("/patients/new", "A patient with that NHS number is already registered.")
    dob = parse_date(date_of_birth)
    if not dob:
        return back("/patients/new", "Enter a valid date of birth.")
    p = m.Patient(given_name=given_name.strip(), family_name=family_name.strip(), nhs_number=number,
                  date_of_birth=dob, sex=sex, address=address, postcode=postcode.upper(), phone=phone,
                  neighbourhood_id=user.team.neighbourhood_id, registered_practice_id=registered_practice_id,
                  living_situation=living_situation, efi_category=efi_category, housebound=bool(housebound),
                  care_home=bool(care_home), end_of_life=bool(end_of_life), consent_to_share=bool(consent_to_share),
                  lead_practitioner_id=user.id)
    p.involvements.append(m.TeamInvolvement(team_id=registered_practice_id, role="Registered GP",
                                            reason="Registered practice"))
    if user.team_id != registered_practice_id:
        p.involvements.append(m.TeamInvolvement(team_id=user.team_id, role="Lead", reason="Registered by team"))
    db.add(p)
    db.flush()
    audit(db, user, "Patient registered", p)
    db.commit()
    return back(f"/patients/{p.id}", "Patient registered to the neighbourhood caseload.")


@app.get("/patients/{pid}", response_class=HTMLResponse)
def patient_detail(pid: int, request: Request, user: m.Practitioner = Depends(current_user),
                   db: Session = Depends(get_db)):
    p = get_patient_or_404(db, pid)
    basis = require_access(db, user, p)
    audit(db, user, "Viewed record", p, basis, break_glass=basis.startswith("Break-glass"))
    spr = spr_client.fetch(user, p, basis) if spr_client.enabled() else None
    if spr:
        audit(db, user, "SPR summary retrieved" if spr.ok else "SPR summary unavailable", p,
              f"Tier {spr.tier}; {sum(spr.source_counts.values())} items" if spr.ok else spr.error)
    db.commit()
    teams = neighbourhood_teams(db, user)
    involved_ids = {i.team_id for i in p.involvements if i.status == "Active"}
    staff = list(db.scalars(select(m.Practitioner).join(m.CareTeam)
                            .where(m.CareTeam.neighbourhood_id == p.neighbourhood_id).order_by(m.Practitioner.name)))
    local = {c.snomed_code for c in p.conditions}
    candidates = [(item, recon.assess_item(item, local), recon.find(db, p.id, item["id"]))
                  for item in (spr.not_in_neighbourhood if spr and spr.ok else [])]
    recs = list(db.scalars(select(m.ConditionReconciliation).where(m.ConditionReconciliation.patient_id == p.id)
                           .order_by(m.ConditionReconciliation.created_at.desc())))
    return render(request, "patient.html", user, active="patients", p=p, basis=basis, r=risk(p), teams=teams,
                  involved_ids=involved_ids, staff=staff, spr=spr, candidates=candidates, recs=recs,
                  currency=assessment_currency(p, recs, unrecorded=sum(1 for c in candidates if c[2] is None)),
                  patient_update=spr_client.pending_patient_update(spr, p.care_plan) if spr else None,
                  open_tasks=sorted((t for t in p.tasks if t.status == "Open"), key=lambda t: t.due_date or date.max),
                  done_tasks=[t for t in p.tasks if t.status == "Done"],
                  referrals=sorted(p.referrals, key=lambda r: r.created_at, reverse=True))


@app.get("/patients/{pid}/break-glass", response_class=HTMLResponse)
def break_glass_form(pid: int, request: Request, user: m.Practitioner = Depends(current_user),
                     db: Session = Depends(get_db)):
    p = get_patient_or_404(db, pid)
    return render(request, "break_glass.html", user, active="patients", p=p)


@app.post("/patients/{pid}/break-glass")
def break_glass(pid: int, reason: str = Form(...), user: m.Practitioner = Depends(current_user),
                db: Session = Depends(get_db)):
    p = get_patient_or_404(db, pid)
    if len(reason.strip()) < 10:
        return back(f"/patients/{pid}/break-glass", "Give a clinical reason of at least ten characters.")
    db.add(m.AccessGrant(practitioner_id=user.id, patient_id=p.id, reason=reason.strip(),
                         expires_at=datetime.now().replace(microsecond=0) + timedelta(hours=4)))
    audit(db, user, "Break-glass access granted", p, reason.strip(), break_glass=True)
    db.commit()
    return back(f"/patients/{pid}", "Emergency access granted for 4 hours. This has been recorded for review.")


def _auto_publish(db: Session, user: m.Practitioner, p: m.Patient, msg: str) -> str:
    """Publish the care plan to the SPR after a change, when an SPR is configured."""
    if not spr_client.enabled() or not p.care_plan:
        return msg
    ok, note = spr_client.publish(user, p, access_basis(db, user, p) or "")
    audit(db, user, "Care plan published to SPR" if ok else "Care plan SPR publication failed", p, note)
    return f"{msg} {note}"


def _writable(db, user, pid) -> m.Patient:
    p = get_patient_or_404(db, pid)
    require_access(db, user, p)
    return p


@app.post("/patients/{pid}/involvements")
def add_involvement(pid: int, team_id: int = Form(...), role: str = Form("Contributing"), reason: str = Form(""),
                    user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    if any(i.team_id == team_id and i.status == "Active" for i in p.involvements):
        return back(f"/patients/{pid}#team", "That team is already part of the care team.")
    team = db.get(m.CareTeam, team_id)
    p.involvements.append(m.TeamInvolvement(team_id=team_id, role=role, reason=reason))
    audit(db, user, "Team added to care team", p, team.name)
    db.commit()
    return back(f"/patients/{pid}#team", f"{team.name} added to the care team.")


@app.post("/involvements/{iid}/discharge")
def discharge_involvement(iid: int, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    inv = db.get(m.TeamInvolvement, iid)
    if not inv:
        raise HTTPException(404, "Not found")
    require_access(db, user, inv.patient)
    inv.status, inv.end_date = "Discharged", date.today()
    audit(db, user, "Team discharged from care team", inv.patient, inv.team.name)
    db.commit()
    return back(f"/patients/{inv.patient_id}#team", f"{inv.team.name} discharged.")


@app.post("/patients/{pid}/lead")
def set_lead(pid: int, practitioner_id: int = Form(...), user: m.Practitioner = Depends(current_user),
             db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    p.lead_practitioner_id = practitioner_id
    lead = db.get(m.Practitioner, practitioner_id)
    audit(db, user, "Lead professional changed", p, lead.name)
    db.commit()
    return back(f"/patients/{pid}", f"Lead professional is now {lead.name}.")


@app.post("/patients/{pid}/careplan")
def save_care_plan(pid: int, what_matters: str = Form(""), status: str = Form("Draft"), review_date: str = Form(""),
                   advance_care_plan: Optional[str] = Form(None), respect_form: Optional[str] = Form(None),
                   preferred_place_of_death: str = Form(""), user: m.Practitioner = Depends(current_user),
                   db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    cp = p.care_plan or m.CarePlan(patient_id=p.id)
    if status == "Agreed" and (cp.status != "Agreed" or not cp.agreed_date):
        cp.agreed_date = date.today()
    cp.status, cp.what_matters = status, what_matters.strip()
    cp.review_date = parse_date(review_date)
    cp.advance_care_plan, cp.respect_form = bool(advance_care_plan), bool(respect_form)
    cp.preferred_place_of_death = preferred_place_of_death or None
    cp.updated_at, cp.updated_by_id = datetime.now().replace(microsecond=0), user.id
    if not p.care_plan:
        db.add(cp)
    audit(db, user, "Care plan updated", p, f"Status: {status}")
    db.flush()
    db.refresh(p)
    msg = _auto_publish(db, user, p, "Care plan saved.")
    db.commit()
    return back(f"/patients/{pid}#plan", msg)


@app.post("/patients/{pid}/goals")
def add_goal(pid: int, description: str = Form(...), owner_team_id: int = Form(...), target_date: str = Form(""),
             user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    if not p.care_plan:
        db.add(m.CarePlan(patient_id=p.id, status="Draft", updated_by_id=user.id))
        db.flush()
        db.refresh(p)
    p.care_plan.goals.append(m.CarePlanGoal(description=description.strip(), owner_team_id=owner_team_id,
                                            target_date=parse_date(target_date)))
    audit(db, user, "Care plan goal added", p, description.strip())
    db.flush()
    msg = _auto_publish(db, user, p, "Goal added to the care plan.")
    db.commit()
    return back(f"/patients/{pid}#plan", msg)


@app.post("/goals/{gid}/status")
def goal_status(gid: int, status: str = Form(...), user: m.Practitioner = Depends(current_user),
                db: Session = Depends(get_db)):
    g = db.get(m.CarePlanGoal, gid)
    if not g:
        raise HTTPException(404, "Not found")
    p = g.care_plan.patient
    require_access(db, user, p)
    g.status = status
    audit(db, user, "Care plan goal updated", p, f"{g.description}: {status}")
    db.flush()
    msg = _auto_publish(db, user, p, "Goal updated.")
    db.commit()
    return back(f"/patients/{p.id}#plan", msg)


@app.post("/patients/{pid}/referrals")
def create_referral(pid: int, to_team_id: int = Form(...), urgency: str = Form("Routine"), reason: str = Form(...),
                    user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    to_team = db.get(m.CareTeam, to_team_id)
    db.add(m.Referral(patient_id=p.id, from_team_id=user.team_id, to_team_id=to_team_id, urgency=urgency,
                      reason=reason.strip(), created_by_id=user.id))
    audit(db, user, "Referral created", p, f"To {to_team.name} ({urgency})")
    db.commit()
    return back(f"/patients/{pid}#referrals", f"Referral sent to {to_team.name}.")


@app.post("/referrals/{rid}/respond")
def respond_referral(rid: int, request: Request, action: str = Form(...), note: str = Form(""),
                     user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    r = db.get(m.Referral, rid)
    if not r:
        raise HTTPException(404, "Not found")
    if r.to_team_id != user.team_id:
        raise HTTPException(403, "Only the receiving team can respond to this referral")
    new_status = {"accept": "Accepted", "decline": "Declined", "complete": "Completed"}.get(action)
    if not new_status:
        raise HTTPException(400, "Unknown action")
    r.status, r.response_note, r.responded_at = new_status, note.strip() or None, datetime.now().replace(microsecond=0)
    p = r.patient
    if new_status == "Accepted" and not any(i.team_id == user.team_id and i.status == "Active" for i in p.involvements):
        p.involvements.append(m.TeamInvolvement(team_id=user.team_id, role="Contributing",
                                                reason=f"Accepted referral from {r.from_team.name}"))
    audit(db, user, f"Referral {new_status.lower()}", p, note.strip())
    db.commit()
    nxt = request.headers.get("referer") or "/referrals"
    return back(nxt.split("?msg=")[0].split("&msg=")[0], f"Referral {new_status.lower()}.")


@app.post("/patients/{pid}/tasks")
def create_task(pid: int, title: str = Form(...), team_id: int = Form(...), assignee_id: str = Form(""),
                due_date: str = Form(""), user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    db.add(m.Task(patient_id=p.id, title=title.strip(), team_id=team_id,
                  assignee_id=int(assignee_id) if assignee_id.isdigit() else None,
                  due_date=parse_date(due_date), created_by_id=user.id))
    audit(db, user, "Task created", p, title.strip())
    db.commit()
    return back(f"/patients/{pid}#tasks", "Task created.")


def _event_for(db: Session, t: m.Task) -> Optional[m.EventInbox]:
    return db.scalar(select(m.EventInbox).where(m.EventInbox.task_id == t.id))


@app.post("/tasks/{tid}/acknowledge")
def acknowledge_task(tid: int, request: Request, user: m.Practitioner = Depends(current_user),
                     db: Session = Depends(get_db)):
    t = db.get(m.Task, tid)
    if not t:
        raise HTTPException(404, "Not found")
    require_access(db, user, t.patient)
    if not t.acknowledged_at:
        t.acknowledged_at, t.acknowledged_by_id = datetime.now().replace(microsecond=0), user.id
        ev = _event_for(db, t)
        if ev and ev.status in ("Assigned", "Escalated"):
            ev.status = "Acknowledged"
        audit(db, user, "Task acknowledged", t.patient, t.title)
        db.commit()
    nxt = request.headers.get("referer") or "/tasks"
    return back(nxt.split("?msg=")[0].split("&msg=")[0], "Task acknowledged.")


@app.post("/tasks/{tid}/complete")
def complete_task(tid: int, request: Request, outcome: str = Form(""), user: m.Practitioner = Depends(current_user),
                  db: Session = Depends(get_db)):
    t = db.get(m.Task, tid)
    if not t:
        raise HTTPException(404, "Not found")
    require_access(db, user, t.patient)
    nxt = (request.headers.get("referer") or "/tasks").split("?msg=")[0].split("&msg=")[0]
    ev = _event_for(db, t)
    if ev and not outcome.strip():
        return back(nxt, "Record what was done before completing a task raised by an event notification.")
    now = datetime.now().replace(microsecond=0)
    t.status, t.completed_at, t.outcome = "Done", now, outcome.strip()
    if not t.acknowledged_at:
        t.acknowledged_at, t.acknowledged_by_id = now, user.id
    if ev:
        ev.status = "Completed"
    audit(db, user, "Task completed", t.patient, t.title + (f": {outcome.strip()}" if outcome.strip() else ""))
    db.commit()
    return back(nxt, "Task completed.")


@app.post("/patients/{pid}/contacts")
def add_contact(pid: int, contact_type: str = Form(...), summary: str = Form(...),
                user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    db.add(m.Contact(patient_id=p.id, practitioner_id=user.id, contact_type=contact_type, summary=summary.strip()))
    audit(db, user, "Contact recorded", p, contact_type)
    db.commit()
    return back(f"/patients/{pid}#timeline", "Contact recorded on the shared timeline.")


# --------------------------------------------------------------------------- Single Patient Record

@app.post("/patients/{pid}/spr/publish")
def spr_publish(pid: int, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    msg = _auto_publish(db, user, p, "")
    db.commit()
    return back(f"/patients/{pid}#plan", msg.strip() or "SPR is not configured.")


@app.post("/patients/{pid}/spr/accept")
def spr_accept_patient_update(pid: int, text: str = Form(...), user: m.Practitioner = Depends(current_user),
                              db: Session = Depends(get_db)):
    """Adopt the patient's own words into the plan, then republish."""
    p = _writable(db, user, pid)
    cp = p.care_plan
    if not cp:
        cp = m.CarePlan(patient_id=p.id, status="Draft")
        db.add(cp)
    cp.what_matters = text.strip()
    cp.updated_at, cp.updated_by_id = datetime.now().replace(microsecond=0), user.id
    audit(db, user, "Adopted patient's 'what matters to me' from SPR", p, text.strip()[:80])
    db.flush()
    db.refresh(p)
    msg = _auto_publish(db, user, p, "The person's own words are now in the plan.")
    db.commit()
    return back(f"/patients/{pid}#plan", msg)


@app.post("/patients/{pid}/spr/adopt-condition")
def spr_adopt_condition(pid: int, resource_id: str = Form(""), confirm_mapping: str = Form(""),
                        user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    """Reconcile a hospital diagnosis found in the SPR, under the versioned reconciliation policy.

    The server retrieves the referenced source diagnosis from the SPR rather than trusting a code and display
    submitted by the browser, gathers instance evidence, and applies the policy. Only a Supported decision (or a
    Conditionally supported one that the practitioner has confirmed) changes the neighbourhood record. Otherwise
    the diagnosis is recorded as pending reconciliation and the cohort and risk are left unchanged."""
    p = _writable(db, user, pid)
    if not resource_id:
        raise HTTPException(400, "A reconciliation must reference the source diagnosis in the SPR (resource_id).")
    basis = access_basis(db, user, p)
    res, err = spr_client.get_condition(user, p, basis, resource_id) if spr_client.enabled() else (None, "SPR not configured.")
    if res is None:
        return back(f"/patients/{pid}#spr", f"Not reconciled: {err}")
    item = spr_client.condition_item(res)
    rec = recon.find(db, p.id, resource_id)
    if rec and rec.status == "Adopted":
        return back(f"/patients/{pid}#spr", "Already adopted into the neighbourhood record.")
    local = {c.snomed_code for c in p.conditions}
    a = recon.assess_item(item, local, confirmed=bool(confirm_mapping))
    if rec is None:
        rec = m.ConditionReconciliation(patient_id=p.id, source_resource_id=resource_id, source_system=item["system_url"],
                                        source_code=item["code"], source_display=item.get("original_display") or item["display"],
                                        source_organisation=item["source_long"])
        db.add(rec)
    recon.apply(rec, a)
    adopt = a["decision"] == "Supported" or (a["decision"] == "Conditionally supported" and confirm_mapping)
    if adopt:
        db.flush()
        p.conditions.append(m.Condition(snomed_code=a["proposed_code"], display=a["proposed_display"] or item["display"],
                                        category=a["category"], onset_date=date.today(), reconciliation_id=rec.id,
                                        terminology_release=a["release"]))
        rec.status, rec.decided_at, rec.decided_by_id = "Adopted", datetime.now().replace(microsecond=0), user.id
        if confirm_mapping:
            rec.reviewer_note = f"{user.name} confirmed the {a['equivalence']} mapping to {a['proposed_code']}."
        audit(db, user, "Condition reconciled from SPR", p,
              f"{item['display']} → SNOMED CT {a['proposed_code']}; {a['decision']}; {recon.POLICY_ID}")
        db.commit()
        db.refresh(p)
        r = risk(p)
        return back(f"/patients/{pid}#spr", f"{a['proposed_display'] or item['display']} adopted from the SPR "
                                            f"({a['decision'].lower()}). Risk is now {r.tier.lower()} (score {r.score}).")
    rec.status = recon.STATUS_FOR.get(a["decision"], "Pending reconciliation")
    if a["decision"] == "Conditionally supported":
        rec.status = "Ready for review"
    audit(db, user, "Condition reconciliation deferred", p, f"{item['display']}: {a['decision']}; {rec.reasons}")
    db.commit()
    why = {"Not assured": "the evidence needed to interpret it could not be established now",
           "Unsupported": "a mandatory requirement fails",
           "Conditionally supported": "the mapping is not equivalent, so it needs your confirmation"}.get(a["decision"], "")
    return back(f"/patients/{pid}#spr", f"Not adopted: {why}. Recorded as {rec.status.lower()}; the cohort and risk "
                                        "assessment are unchanged.")


@app.post("/patients/{pid}/reconciliations/{rid}/reassess")
def reconciliation_reassess(pid: int, rid: int, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    rec = db.get(m.ConditionReconciliation, rid)
    if not rec or rec.patient_id != p.id:
        raise HTTPException(404, "Not found")
    if rec.status == "Adopted":
        note = recon.check_adopted(db, rec) or "No terminology change affects this adopted diagnosis."
    else:
        recon.reassess(db, rec)
        note = f"Reassessed: {rec.decision_status}. Status: {rec.status}."
    audit(db, user, "Reconciliation reassessed", p, note)
    db.commit()
    return back(f"/patients/{pid}#spr", note)


@app.post("/patients/{pid}/reconciliations/{rid}/dismiss")
def reconciliation_dismiss(pid: int, rid: int, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    p = _writable(db, user, pid)
    rec = db.get(m.ConditionReconciliation, rid)
    if not rec or rec.patient_id != p.id or rec.status == "Adopted":
        raise HTTPException(404, "Not found")
    rec.status, rec.decided_at, rec.decided_by_id = "Dismissed", datetime.now().replace(microsecond=0), user.id
    audit(db, user, "Reconciliation dismissed", p, rec.source_display)
    db.commit()
    return back(f"/patients/{pid}#spr", "Dismissed. The source diagnosis remains in the SPR.")


@app.post("/resilience/run", tags=["Resilience"])
def resilience_run():
    """Probe the terminology service now and reassess reconciliations if it has recovered or changed release."""
    return resilience_tick()


@app.get("/api/resilience", tags=["Resilience"])
def api_resilience(db: Session = Depends(get_db)):
    from terminology import client as terminology
    counts = {}
    for st, in db.execute(select(m.ConditionReconciliation.status)):
        counts[st] = counts.get(st, 0) + 1
    return {"terminology": terminology.probe(), "cache": terminology.cache_stats(), "loop": RESILIENCE,
            "reconciliations": counts, "policy": recon.POLICY_ID}


@app.post("/demo/terminology-cache", tags=["Demonstration"])
async def app_demo_cache(request: Request):
    """Demonstration only: control this application's cached terminology evidence (as the SPR's endpoint)."""
    from terminology import client as terminology
    data = await request.json()
    action = data.get("action", "clear")
    if action == "clear":
        terminology.clear_cache()
    elif action == "max-age":
        terminology.set_max_age(data.get("operation", "all"), int(data.get("seconds", 0)))
    elif action == "reset":
        terminology.reset_policy()
    return terminology.cache_stats()


@app.post("/spr/publish-all")
def spr_publish_all(user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    """Publish every agreed plan this user can legitimately access."""
    done = failed = 0
    for p in neighbourhood_patients(db, user):
        if p.care_plan and p.care_plan.status == "Agreed" and access_basis(db, user, p):
            ok, note = spr_client.publish(user, p, access_basis(db, user, p))
            audit(db, user, "Care plan published to SPR" if ok else "Care plan SPR publication failed", p, note)
            done, failed = done + ok, failed + (not ok)
    db.commit()
    return back("/", f"{done} agreed care plans published to the SPR" + (f", {failed} failed." if failed else "."))


# --------------------------------------------------------------------------- event notifications

EVENT_ACTIONS = {
    "hospital-admission": ("Admitted to hospital: contact the ward and plan support for discharge", 1),
    "hospital-discharge": ("Discharged from hospital: contact within 48 hours and review the care plan", 2),
    "care-plan-patient-contribution": ("Review the person's update to 'what matters to me' and adopt it if agreed", 3),
}


@app.post("/events/inbox", include_in_schema=True, tags=["Events"])
async def events_inbox(request: Request, db: Session = Depends(get_db)):
    """Receive a lightweight CloudEvents notification and act on it."""
    if request.headers.get("x-subscription-token") != events_client.TOKEN:
        raise HTTPException(401, "Unknown subscription token")
    ev = await request.json()
    if db.scalar(select(m.EventInbox).where(m.EventInbox.event_id == ev.get("id"))):
        return {"status": "duplicate"}
    nhs = (ev.get("data") or {}).get("nhs_number", "")
    etype = ev.get("type", "")
    try:
        occurred = datetime.fromisoformat(ev["time"]).replace(tzinfo=None) if ev.get("time") else None
    except ValueError:
        occurred = None
    row = m.EventInbox(event_id=ev.get("id", ""), event_type=etype, nhs_number=nhs, occurred_at=occurred,
                       source=ev.get("source", ""), dataref=ev.get("dataref", ""))
    p = db.scalar(select(m.Patient).where(m.Patient.nhs_number == nhs))
    if etype not in EVENT_ACTIONS:
        row.status, row.action_taken = "Ignored", "Event type not handled"
    elif not p:
        row.status, row.action_taken = "Not on caseload", "No neighbourhood record for this NHS number"
    else:
        row.patient_id = p.id
        title, days = EVENT_ACTIONS[etype]
        lead = p.lead_practitioner
        team_id = lead.team_id if lead else p.registered_practice_id
        when = (occurred or datetime.now()).date()
        task = m.Task(patient_id=p.id, title=title, team_id=team_id, assignee_id=lead.id if lead else None,
                      due_date=date.today() + timedelta(days=days), source="Event")
        db.add(task)
        db.flush()
        row.task_id, row.status, row.assigned_at = task.id, "Assigned", datetime.now().replace(microsecond=0)
        actions = [f"Task assigned to {db.get(m.CareTeam, team_id).name}" + (f" ({lead.name})" if lead else "")]
        if etype == "hospital-admission":
            p.nel_admissions_12m += 1
            actions.append("admission count updated from the source")
            mdt = db.scalar(select(m.MDTMeeting).where(m.MDTMeeting.status == "Planned",
                                                       m.MDTMeeting.scheduled_for >= datetime.now())
                            .order_by(m.MDTMeeting.scheduled_for))
            if mdt and not any(c.patient_id == p.id for c in mdt.cases):
                db.add(m.MDTCase(meeting_id=mdt.id, patient_id=p.id, status="Listed",
                                 reason=f"Admitted to hospital on {when:%d %b %Y} (event notification)"))
                actions.append(f"listed for the MDT on {mdt.scheduled_for:%d %b}")
            elif mdt:
                actions.append(f"already listed for the MDT on {mdt.scheduled_for:%d %b}")
        row.action_taken = "; ".join(actions)
        audit(db, None, f"Event received: {etype}", p, row.action_taken)
    db.add(row)
    db.commit()
    return {"status": row.status, "action_taken": row.action_taken}


@app.get("/events", response_class=HTMLResponse)
def events_page(request: Request, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    items = list(db.scalars(select(m.EventInbox).order_by(m.EventInbox.received_at.desc(), m.EventInbox.id.desc()).limit(100)))
    basis = {e.id: access_basis(db, user, e.patient) if e.patient else None for e in items}
    return render(request, "events.html", user, active="events", items=items, basis=basis,
                  status=events_client.STATUS, types=events_client.EVENT_TYPES)


# --------------------------------------------------------------------------- worklists

@app.get("/referrals", response_class=HTMLResponse)
def referrals(request: Request, box: str = "in", status: str = "Pending",
              user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    col = m.Referral.to_team_id if box == "in" else m.Referral.from_team_id
    stmt = select(m.Referral).where(col == user.team_id).order_by(m.Referral.created_at.desc())
    if status:
        stmt = stmt.where(m.Referral.status == status)
    items = list(db.scalars(stmt))
    return render(request, "referrals.html", user, active="referrals", items=items, box=box, status=status,
                  basis={r.patient_id: access_basis(db, user, r.patient) for r in items})


@app.get("/tasks", response_class=HTMLResponse)
def tasks(request: Request, scope: str = "team", show: str = "open",
          user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(m.Task).where(m.Task.team_id == user.team_id)
    if scope == "mine":
        stmt = select(m.Task).where(m.Task.assignee_id == user.id)
    if show == "open":
        stmt = stmt.where(m.Task.status == "Open")
    items = sorted(db.scalars(stmt), key=lambda t: (t.status != "Open", t.due_date or date.max))
    return render(request, "tasks.html", user, active="tasks", items=items, scope=scope, show=show,
                  basis={t.patient_id: access_basis(db, user, t.patient) for t in items})


@app.get("/mdt", response_class=HTMLResponse)
def mdt_list(request: Request, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    meetings = list(db.scalars(select(m.MDTMeeting).where(m.MDTMeeting.neighbourhood_id == user.team.neighbourhood_id)
                               .order_by(m.MDTMeeting.scheduled_for.desc())))
    return render(request, "mdt_list.html", user, active="mdt", meetings=meetings)


@app.post("/mdt")
def mdt_create(title: str = Form(...), when: str = Form(...), location: str = Form(""),
               user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    try:
        at = datetime.fromisoformat(when)
    except ValueError:
        return back("/mdt", "Enter a valid date and time.")
    mt = m.MDTMeeting(neighbourhood_id=user.team.neighbourhood_id, title=title, scheduled_for=at, location=location)
    db.add(mt)
    db.flush()
    audit(db, user, "MDT meeting scheduled", detail=f"{title} on {at:%d %b %Y %H:%M}")
    db.commit()
    return back(f"/mdt/{mt.id}", "MDT meeting scheduled. Add patients to the case list.")


@app.get("/mdt/{mid}", response_class=HTMLResponse)
def mdt_detail(mid: int, request: Request, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    mt = db.get(m.MDTMeeting, mid)
    if not mt:
        raise HTTPException(404, "Meeting not found")
    listed = {c.patient_id for c in mt.cases}
    candidates = [p for p in neighbourhood_patients(db, user) if p.id not in listed and access_basis(db, user, p)]
    candidates.sort(key=lambda p: risk(p).score, reverse=True)
    return render(request, "mdt_detail.html", user, active="mdt", mt=mt, candidates=candidates,
                  teams=neighbourhood_teams(db, user),
                  basis={c.patient_id: access_basis(db, user, c.patient) for c in mt.cases})


@app.post("/mdt/{mid}/cases")
def mdt_add_case(mid: int, patient_id: int = Form(...), reason: str = Form(...),
                 user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    mt = db.get(m.MDTMeeting, mid)
    p = _writable(db, user, patient_id)
    db.add(m.MDTCase(meeting_id=mt.id, patient_id=p.id, reason=reason.strip()))
    audit(db, user, "Listed for MDT", p, f"{mt.title}, {mt.scheduled_for:%d %b %Y}")
    db.commit()
    return back(f"/mdt/{mid}", f"{p.given_name} {p.family_name} added to the case list.")


@app.post("/mdt/cases/{cid}")
def mdt_record_case(cid: int, discussion: str = Form(""), outcome: str = Form(""), action_title: str = Form(""),
                    action_team_id: str = Form(""), action_due: str = Form(""),
                    user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    c = db.get(m.MDTCase, cid)
    if not c:
        raise HTTPException(404, "Not found")
    require_access(db, user, c.patient)
    c.discussion, c.outcome, c.status = discussion.strip(), outcome.strip(), "Discussed"
    c.meeting.status = "Held"
    if action_title.strip() and action_team_id.isdigit():
        db.add(m.Task(patient_id=c.patient_id, title=action_title.strip(), team_id=int(action_team_id),
                      due_date=parse_date(action_due), source="MDT", created_by_id=user.id))
    audit(db, user, "MDT outcome recorded", c.patient, outcome.strip())
    db.commit()
    return back(f"/mdt/{c.meeting_id}", "Outcome recorded" + (" and action created." if action_title.strip() else "."))


@app.get("/teams", response_class=HTMLResponse)
def teams_page(request: Request, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    teams = neighbourhood_teams(db, user)
    patients = neighbourhood_patients(db, user)
    caseload = {t.id: sum(1 for p in patients for i in p.involvements if i.team_id == t.id and i.status == "Active")
                for t in teams}
    return render(request, "teams.html", user, active="teams", teams=teams, caseload=caseload,
                  nb=user.team.neighbourhood)


@app.get("/audit", response_class=HTMLResponse)
def audit_page(request: Request, patient_id: str = "", bg: str = "", user: m.Practitioner = Depends(current_user),
               db: Session = Depends(get_db)):
    stmt = select(m.AuditEvent).order_by(m.AuditEvent.at.desc(), m.AuditEvent.id.desc()).limit(300)
    if patient_id.isdigit():
        stmt = stmt.where(m.AuditEvent.patient_id == int(patient_id))
    if bg:
        stmt = stmt.where(m.AuditEvent.break_glass.is_(True))
    return render(request, "audit.html", user, active="audit", events=list(db.scalars(stmt)),
                  patient_id=patient_id, bg=bg)


# --------------------------------------------------------------------------- JSON API and FHIR

def _summary(p: m.Patient, basis: Optional[str]) -> dict:
    r = risk(p)
    base = {"id": p.id, "nhs_number": p.nhs_number, "restricted": basis is None}
    if basis is None:
        return base
    return {**base, "name": f"{p.given_name} {p.family_name}", "age": age(p.date_of_birth), "sex": p.sex,
            "registered_practice": p.registered_practice.name,
            "lead_professional": p.lead_practitioner.name if p.lead_practitioner else None,
            "cohorts": cohorts(p), "condition_groups": condition_groups(p),
            "risk": {"score": r.score, "tier": r.tier, "reasons": r.reasons},
            "care_plan": care_plan_state(p),
            "care_team": [{"team": i.team.name, "role": i.role} for i in p.involvements if i.status == "Active"],
            "access_basis": basis}


@app.get("/api/patients", tags=["API"])
def api_patients(user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    """Neighbourhood caseload. Restricted records are returned as identifiers only."""
    return [_summary(p, access_basis(db, user, p)) for p in neighbourhood_patients(db, user)]


@app.get("/api/patients/{pid}", tags=["API"])
def api_patient(pid: int, user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    p = get_patient_or_404(db, pid)
    basis = require_access(db, user, p)
    audit(db, user, "Viewed record (API)", p, basis)
    db.commit()
    return _summary(p, basis)


@app.get("/api/events", tags=["API"])
def api_events(user: m.Practitioner = Depends(current_user), db: Session = Depends(get_db)):
    """Event notifications received (identifiers only; open the record for detail)."""
    rows = db.scalars(select(m.EventInbox).order_by(m.EventInbox.received_at.desc()).limit(100))
    return [{"event_id": e.event_id, "type": e.event_type, "nhs_number": e.nhs_number, "status": e.status,
             "action_taken": e.action_taken, "received_at": e.received_at.isoformat()} for e in rows]


@app.get("/fhir/Patient/{pid}/$everything", tags=["FHIR"])
def fhir_everything(pid: int, request: Request, user: m.Practitioner = Depends(current_user),
                    db: Session = Depends(get_db)):
    """Patient-level FHIR R4 Bundle shaped towards UK Core (illustrative, not validated)."""
    p = get_patient_or_404(db, pid)
    basis = require_access(db, user, p)
    audit(db, user, "FHIR export", p, basis)
    db.commit()
    # Served as a named download: browsers do not display application/fhir+json, so the
    # readable view is /patients/{pid}/fhir and this endpoint is for systems and downloads.
    return JSONResponse(patient_bundle(p, str(request.base_url)), media_type="application/fhir+json",
                        headers={"Content-Disposition": f'attachment; filename="patient-{p.id}-bundle.json"'})


@app.get("/patients/{pid}/fhir", response_class=HTMLResponse)
def fhir_view(pid: int, request: Request, user: m.Practitioner = Depends(current_user),
              db: Session = Depends(get_db)):
    """Readable view of the same FHIR bundle, for people rather than systems."""
    import json
    from collections import Counter
    from .fhir import describe
    p = get_patient_or_404(db, pid)
    basis = require_access(db, user, p)
    audit(db, user, "FHIR export viewed", p, basis)
    db.commit()
    bundle = patient_bundle(p, str(request.base_url))
    rows = [{"type": e["resource"]["resourceType"], "id": e["resource"]["id"],
             "profile": (e["resource"].get("meta", {}).get("profile") or [""])[0].rsplit("/", 1)[-1],
             "summary": describe(e["resource"])} for e in bundle["entry"]]
    counts = Counter(r["type"] for r in rows)
    return render(request, "fhir.html", user, active="patients", p=p, rows=rows, counts=counts,
                  pretty=json.dumps(bundle, indent=2, ensure_ascii=False))
