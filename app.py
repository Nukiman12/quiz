import os, time, json, io, csv, random, re
import anthropic
from dotenv import load_dotenv
from flask import Flask, request, jsonify, render_template, redirect, url_for, session, send_file, abort

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
from flask_cors import CORS
from flask_socketio import SocketIO, emit
from sqlalchemy import create_engine, Column, Integer, String, Text, Boolean, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship

app = Flask(__name__)
CORS(app)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret")
TEACHER_PASSWORD = os.environ.get("TEACHER_PASSWORD", "teacher123")

# Socket.IO: eventlet қолданбаймыз (Windows/Py3.13 үйлесімді)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

DB_PATH = os.path.join(os.path.dirname(__file__), "quiz.db")
engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})
Base = declarative_base()
SessionLocal = sessionmaker(bind=engine)
db = SessionLocal()

# --------- Модельдер ---------
class Student(Base):
    __tablename__ = "students"
    id = Column(Integer, primary_key=True)
    nickname = Column(String, nullable=False)
    joined_at = Column(Integer, default=lambda: int(time.time()))
    attempts = relationship("Attempt", back_populates="student", cascade="all, delete-orphan")

class TestSession(Base):
    __tablename__ = "testsessions"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    created_at = Column(Integer, default=lambda: int(time.time()))
    is_active = Column(Boolean, default=True)
    common_start = Column(Boolean, default=False)
    start_time = Column(Integer, nullable=True)      # UNIX epoch (сек)
    duration_sec = Column(Integer, default=0)        # 0 = шектеусіз
    categories_json = Column(Text, default="[]")
    total_questions = Column(Integer, default=9)
    lock_back = Column(Boolean, default=True)        # артқа қайтуды бұғаттау
    attempts = relationship("Attempt", back_populates="session", cascade="all, delete-orphan")

class Attempt(Base):
    __tablename__ = "attempts"
    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("testsessions.id"), nullable=True)
    created_at = Column(Integer, default=lambda: int(time.time()))
    finished_at = Column(Integer, nullable=True)

    total_questions = Column(Integer, default=0)
    current_index = Column(Integer, default=0)       # 0..N-1
    plan_json = Column(Text, default="[]")
    config_json = Column(Text, default="{}")

    streak_correct = Column(Integer, default=0)      # серия
    mistakes = Column(Integer, default=0)            # қателер (жүректер)

    student = relationship("Student", back_populates="attempts")
    session = relationship("TestSession", back_populates="attempts")
    results = relationship("Result", back_populates="attempt", cascade="all, delete-orphan")

class Result(Base):
    __tablename__ = "results"
    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False)
    attempt_id = Column(Integer, ForeignKey("attempts.id"), nullable=False)
    question_id = Column(String, nullable=False)
    answer = Column(Text, nullable=False)
    correct = Column(Boolean, default=False)
    ts = Column(Integer, default=lambda: int(time.time()))
    attempt = relationship("Attempt", back_populates="results")

Base.metadata.create_all(engine)

# --------- Сұрақтар ---------
QUESTIONS_PATH = os.path.join(os.path.dirname(__file__), "data", "questions_kz.json")
with open(QUESTIONS_PATH, "r", encoding="utf-8") as f:
    QUESTIONS = json.load(f)
Q_BY_ID = {q["id"]: q for q in QUESTIONS}

def save_questions():
    with open(QUESTIONS_PATH, "w", encoding="utf-8") as f:
        json.dump(QUESTIONS, f, ensure_ascii=False, indent=2)

def sample_plan(categories, total):
    pool = [q for q in QUESTIONS if q["category"] in categories]
    if not pool:
        raise ValueError("Таңдалған санаттар бойынша сұрақ табылмады.")
    rnd = random.Random()
    rnd.shuffle(pool)
    return [q["id"] for q in pool[:total]]

def is_teacher(): return session.get("teacher") is True

def session_remaining_seconds(ts: TestSession):
    if not ts or not ts.duration_sec or not ts.start_time:
        return None
    remain = ts.start_time + ts.duration_sec - int(time.time())
    return max(0, remain)

# --------- Беттер ---------
@app.route("/")
def index(): return render_template("student.html")

@app.route("/teacher")
def teacher():
    if not is_teacher(): return redirect(url_for("login", next="/teacher"))
    return render_template("teacher.html")

@app.route("/admin")
def admin():
    if not is_teacher(): return redirect(url_for("login", next="/admin"))
    return render_template("admin.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        pwd = (request.form.get("password") or "").strip()
        if pwd == TEACHER_PASSWORD:
            session["teacher"] = True
            session.permanent = True
            return redirect(request.args.get("next") or "/teacher")
        return render_template("login.html", error="Қате құпиясөз")
    return render_template("login.html")

@app.route("/logout")
def logout(): session.clear(); return redirect("/")

# --------- API: студент тіркеу ---------
@app.route("/api/register", methods=["POST"])
def api_register():
    data = request.get_json(force=True, silent=True) or {}
    nickname = (data.get("nickname") or "").strip()
    if not nickname: return jsonify({"error":"Никнейм қажет"}), 400
    s = Student(nickname=nickname); db.add(s); db.commit()

    # құрылғы логы
    dev = data.get("device_info") or {}
    ip = request.headers.get("X-Forwarded-For", request.remote_addr)
    logs_dir = os.path.join(os.path.dirname(__file__), "logs")
    os.makedirs(logs_dir, exist_ok=True)
    try:
        with open(os.path.join(logs_dir, "devices.log"), "a", encoding="utf-8") as f:
            f.write(f"{int(time.time())}\t{s.id}\t{nickname}\t{ip}\t{request.headers.get('User-Agent')}\t{json.dumps(dev, ensure_ascii=False)}\n")
    except Exception:
        pass

    return jsonify({"student_id": s.id, "nickname": s.nickname})

# --------- API: тестті бастау ---------
@app.route("/api/start", methods=["POST"])
def api_start():
    data = request.get_json(force=True, silent=True) or {}
    sid = data.get("student_id")
    total = int(data.get("total") or 9)
    categories = data.get("categories") or []
    stu = db.query(Student).filter(Student.id == sid).first()
    if not stu: return jsonify({"error":"Студент табылмады"}), 404

    act = db.query(TestSession).filter(TestSession.is_active == True).order_by(TestSession.id.desc()).first()
    if act:
        categories = json.loads(act.categories_json or "[]") or categories
        total = act.total_questions or total
    if not categories: categories = sorted({q["category"] for q in QUESTIONS})

    plan_ids = sample_plan(categories, total)
    att = Attempt(
        student_id=sid,
        session_id=act.id if act else None,
        total_questions=total,
        current_index=0,
        plan_json=json.dumps(plan_ids, ensure_ascii=False),
        config_json=json.dumps({"categories": categories, "total": total}, ensure_ascii=False),
        streak_correct=0,
        mistakes=0
    )
    db.add(att); db.commit()

    # Ортақ старт күту
    if act and act.common_start and (not act.start_time or int(time.time()) < act.start_time):
        return jsonify({"attempt_id": att.id, "student_id": sid, "total": total,
                        "waiting": True, "start_time": act.start_time, "duration_sec": act.duration_sec})

    qid = plan_ids[0]; q = Q_BY_ID[qid]
    safe_q = {"id": q["id"], "idx": 0, "q": q["q"], "options": q["options"], "category": q["category"], "level": q["level"]}
    return jsonify({"attempt_id": att.id, "student_id": sid, "question": safe_q, "total": total,
                    "duration_sec": act.duration_sec if act else 0, "start_time": act.start_time if act else None})

# --------- API: күту/келесі сұрақ ---------
@app.route("/api/wait_or_question")
def api_wait_or_question():
    att_id = request.args.get("attempt_id", type=int)
    att = db.query(Attempt).filter(Attempt.id == att_id).first()
    if not att: return jsonify({"error":"Attempt табылмады"}), 404
    act = att.session
    if act and act.common_start:
        if not act.start_time or int(time.time()) < act.start_time:
            return jsonify({"waiting": True, "start_time": act.start_time, "duration_sec": act.duration_sec})
    plan = json.loads(att.plan_json or "[]")
    if att.current_index >= len(plan):
        return jsonify({"done": True, "total": att.total_questions, "current_index": att.current_index})
    q = Q_BY_ID[plan[att.current_index]]
    safe_q = {"id": q["id"], "idx": att.current_index, "q": q["q"], "options": q["options"], "category": q["category"], "level": q["level"]}
    return jsonify({"done": False, "question": safe_q, "total": att.total_questions, "current_index": att.current_index})

# --------- API: жауап жіберу ---------
@app.route("/api/submit", methods=["POST"])
def api_submit():
    data = request.get_json(force=True, silent=True) or {}
    att_id = int(data.get("attempt_id"))
    qid = data.get("question_id")
    answer = data.get("answer")

    att = db.query(Attempt).filter(Attempt.id == att_id).first()
    if not att: return jsonify({"error":"Attempt табылмады"}), 404
    act = att.session

    # Уақыт бітсе — аяқтау
    if act and act.duration_sec and act.start_time and int(time.time()) >= act.start_time + act.duration_sec:
        att.finished_at = att.finished_at or int(time.time()); db.commit()
        return jsonify({"done": True, "reason":"time_over"})

    plan = json.loads(att.plan_json or "[]")
    if att.current_index >= len(plan): return jsonify({"done": True})

    expected_qid = plan[att.current_index]
    if qid != expected_qid:
        if not act or act.lock_back:
            return jsonify({"error":"Рет бойынша жауап беріңіз"}), 400
        try:
            new_idx = plan.index(qid); att.current_index = new_idx
        except ValueError:
            return jsonify({"error":"Бұл сұрақ осы попыткаға тиесілі емес"}), 400

    q = Q_BY_ID.get(qid)
    if not q: return jsonify({"error":"Сұрақ табылмады"}), 404

    correct = (str(answer).strip() == str(q["answer"]).strip())
    r = Result(student_id=att.student_id, attempt_id=att.id, question_id=qid, answer=str(answer), correct=bool(correct))
    db.add(r)

    # ---- ЛОГИКА: Серия + 3 жүрек ----
    if correct:
        att.streak_correct = (att.streak_correct or 0) + 1   # серия өшпейді, тек қате кезінде нөлге
    else:
        att.mistakes = (att.mistakes or 0) + 1               # қате → жүрек кеміді
        att.streak_correct = 0                               # бірінші қате → серия нөлге

    att.current_index += 1

    # Аяқтау шарттары:
    finish = False
    if att.current_index >= att.total_questions: finish = True
    if att.streak_correct >= 10: finish = True                      # 10 дұрыс қатарынан
    if (att.mistakes or 0) >= 3: finish = True                      # 3 қате (жүректер таусылды)

    if finish:
        att.finished_at = int(time.time())
    db.commit()

    # Socket.IO хабарлау (broadcast параметрі ЖОҚ)
    socketio.emit("progress_update", {"attempt_id": att.id})

    return jsonify({
        "ok": True,
        "correct": correct,
        "correct_answer": q["answer"],
        "next_index": att.current_index,
        "done": att.finished_at is not None,
        "streak": att.streak_correct,
        "mistakes": att.mistakes,
        "hearts_left": max(0, 3 - (att.mistakes or 0))
    })

# --------- API: прогресс ---------
@app.route("/api/progress")
def api_progress():
    attempts = db.query(Attempt).order_by(Attempt.id.desc()).limit(250).all()
    out = []
    for a in attempts:
        answered = len(a.results)
        correct = sum(1 for r in a.results if r.correct)
        remain = session_remaining_seconds(a.session) if a.session else None
        out.append({
            "attempt_id": a.id,
            "student_id": a.student_id,
            "nickname": a.student.nickname if a.student else "—",
            "created_at": a.created_at,
            "finished_at": a.finished_at,
            "answered": answered,
            "correct": correct,
            "total": a.total_questions,
            "progress_pct": round((answered / a.total_questions) * 100, 1) if a.total_questions else 0.0,
            "session_id": a.session_id,
            "remain_sec": remain
        })
    return jsonify(out)

# --------- Admin: сессия жасау/жабу/тізім ---------
@app.route("/api/admin/create_session", methods=["POST"])
def api_admin_create_session():
    if not is_teacher(): return abort(403)
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or "Сессия").strip()
    total = int(data.get("total_questions") or 9)
    categories = data.get("categories") or []
    duration_sec = int(data.get("duration_sec") or 0)
    common_start = bool(data.get("common_start") or False)
    start_time = int(data.get("start_time") or 0) or None
    lock_back = bool(data.get("lock_back") if data.get("lock_back") is not None else True)

    if not categories: categories = sorted({q["category"] for q in QUESTIONS})

    ts = TestSession(
        name=name, is_active=True, common_start=common_start, start_time=start_time,
        duration_sec=duration_sec, categories_json=json.dumps(categories, ensure_ascii=False),
        total_questions=total, lock_back=lock_back
    )
    db.add(ts); db.commit()
    socketio.emit("session_update", {"session_id": ts.id})
    return jsonify({"ok": True, "session_id": ts.id})

@app.route("/api/admin/end_session", methods=["POST"])
def api_admin_end_session():
    if not is_teacher(): return abort(403)
    data = request.get_json(force=True, silent=True) or {}
    sid = data.get("session_id")
    ts = db.query(TestSession).filter(TestSession.id == sid).first()
    if not ts: return jsonify({"error":"Сессия табылмады"}), 404
    ts.is_active = False; db.commit()
    socketio.emit("session_update", {"session_id": ts.id})
    return jsonify({"ok": True})

@app.route("/api/admin/list_sessions")
def api_admin_list_sessions():
    if not is_teacher(): return abort(403)
    sessions = db.query(TestSession).order_by(TestSession.id.desc()).limit(100).all()
    out = []
    for s in sessions:
        out.append({
            "id": s.id, "name": s.name, "is_active": s.is_active, "common_start": s.common_start,
            "start_time": s.start_time, "duration_sec": s.duration_sec,
            "categories": json.loads(s.categories_json or "[]"),
            "total_questions": s.total_questions, "lock_back": s.lock_back, "created_at": s.created_at
        })
    return jsonify(out)

# --------- Admin: ИИ арқылы сұрақ генерациялау ---------
_anthropic_client = None

def get_anthropic_client():
    global _anthropic_client
    if _anthropic_client is None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY орнатылмаған (переменная окружения не задана)")
        _anthropic_client = anthropic.Anthropic()
    return _anthropic_client

GENERATION_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "q": {"type": "string"},
                    "options": {"type": "array", "items": {"type": "string"}},
                    "answer": {"type": "string"},
                    "level": {"type": "string", "enum": ["A", "B", "C"]}
                },
                "required": ["q", "options", "answer", "level"],
                "additionalProperties": False
            }
        }
    },
    "required": ["questions"],
    "additionalProperties": False
}

@app.route("/api/admin/generate_questions", methods=["POST"])
def api_admin_generate_questions():
    if not is_teacher(): return abort(403)
    data = request.get_json(force=True, silent=True) or {}
    category = (data.get("category") or "").strip()
    if not category:
        return jsonify({"error": "Санат (category) қажет"}), 400
    topic = (data.get("topic") or category).strip()
    level = (data.get("level") or "").strip().upper()
    try:
        count = max(1, min(30, int(data.get("count") or 5)))
    except (TypeError, ValueError):
        count = 5

    # Бар сұрақтарды қайталамау үшін мысал ретінде береміз
    existing = [q["q"] for q in QUESTIONS if q["category"] == category][:40]

    level_line = f"Барлық сұрақтың деңгейі: {level}." if level in ("A", "B", "C") else \
        "Деңгейлерді аралас бер: A (оңай), B (орташа), C (қиын)."
    user_prompt = (
        f"Тақырып: {topic}\n"
        f"Санат: {category}\n"
        f"Сұрақ саны: {count}\n"
        f"{level_line}\n"
        + (("Бұл сұрақтар базада бар, оларды қайталама:\n- " + "\n- ".join(existing) + "\n") if existing else "")
    )

    try:
        client = get_anthropic_client()
        response = client.messages.create(
            model="claude-opus-4-8",
            max_tokens=16000,
            system=(
                "Сен колледж студенттеріне арналған информатика тесттерін құрастыратын әдіскерсің. "
                "Сұрақтарды қазақ тілінде жаз (бағдарламалық интерфейс атаулары ағылшынша қала береді, "
                "мысалы 'File → Save'). Әр сұраққа 3 жауап нұсқасын бер, дұрыс жауап біреу ғана болсын "
                "және ол options тізімінің ішінде сөзбе-сөз болуы керек. Дұрыс жауаптың орнын араластыр. "
                "Деңгейлер: A — оңай (анықтамалар, негізгі әрекеттер), B — орташа, C — қиын (талдау, тәжірибе)."
            ),
            messages=[{"role": "user", "content": user_prompt}],
            output_config={"format": {"type": "json_schema", "schema": GENERATION_SCHEMA}},
        )
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 500
    except anthropic.AuthenticationError:
        return jsonify({"error": "ANTHROPIC_API_KEY жарамсыз"}), 500
    except anthropic.RateLimitError:
        return jsonify({"error": "API лимиті асып кетті, сәл кейінірек қайталаңыз"}), 429
    except anthropic.APIError as e:
        return jsonify({"error": f"Anthropic API қатесі: {e.message}"}), 502

    if response.stop_reason == "refusal":
        return jsonify({"error": "Модель бұл тақырыпқа сұрақ құрастырудан бас тартты"}), 422

    text = next(b.text for b in response.content if b.type == "text")
    generated = json.loads(text)["questions"]

    slug = re.sub(r"[^a-z0-9]+", "", category.lower()) or "ai"
    batch = int(time.time())
    added = []
    for i, g in enumerate(generated):
        options = [str(o).strip() for o in g["options"]]
        answer = str(g["answer"]).strip()
        if answer not in options or len(options) < 2:
            continue  # жарамсыз сұрақты өткізіп жібереміз
        new_q = {
            "id": f"{slug}-ai{batch}-{i+1}",
            "category": category,
            "level": g["level"],
            "q": str(g["q"]).strip(),
            "options": options,
            "answer": answer,
        }
        QUESTIONS.append(new_q)
        Q_BY_ID[new_q["id"]] = new_q
        added.append(new_q)

    if added:
        save_questions()

    return jsonify({"ok": True, "added": len(added), "questions": added})

# --------- Экспорт ---------
@app.route("/admin/export.csv")
def export_csv():
    if not is_teacher(): return redirect(url_for("login", next="/admin"))
    rows = []
    atts = db.query(Attempt).order_by(Attempt.id.asc()).all()
    for a in atts:
        for r in a.results:
            q = Q_BY_ID.get(r.question_id, {})
            rows.append([
                a.id, a.student_id, a.student.nickname if a.student else "", a.session_id,
                r.question_id, q.get("q",""), q.get("category",""), q.get("level",""),
                r.answer, int(r.correct), r.ts, (a.mistakes or 0), (a.streak_correct or 0)
            ])
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(["attempt_id","student_id","nickname","session_id","question_id","question","category","level","answer","correct","timestamp","mistakes","streak"])
    w.writerows(rows); data = buf.getvalue().encode("utf-8-sig")
    return send_file(io.BytesIO(data), mimetype="text/csv; charset=utf-8",
                     as_attachment=True, download_name="results.csv")

@app.route("/admin/export.xlsx")
def export_xlsx():
    if not is_teacher(): return redirect(url_for("login", next="/admin"))
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    rows = []
    atts = db.query(Attempt).order_by(Attempt.id.asc()).all()
    for a in atts:
        for r in a.results:
            q = Q_BY_ID.get(r.question_id, {})
            rows.append([
                a.id, a.student_id, a.student.nickname if a.student else "", a.session_id,
                r.question_id, q.get("q",""), q.get("category",""), q.get("level",""),
                r.answer, int(r.correct), r.ts, (a.mistakes or 0), (a.streak_correct or 0)
            ])
    wb = Workbook(); ws = wb.active; ws.title = "results"
    headers = ["attempt_id","student_id","nickname","session_id","question_id","question","category","level","answer","correct","timestamp","mistakes","streak"]
    ws.append(headers)
    for row in rows: ws.append(row)
    for i in range(1, len(headers)+1):
        ws.column_dimensions[get_column_letter(i)].width = 22
    bio = io.BytesIO(); wb.save(bio); bio.seek(0)
    return send_file(bio, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     as_attachment=True, download_name="results.xlsx")

# --------- Socket.IO ---------
@socketio.on("connect")
def on_connect():
    emit("connected", {"ok": True})

if __name__ == "__main__":
    # сыртқы желіден көру үшін 0.0.0.0
    socketio.run(app, host="0.0.0.0", port=5000, debug=True)
