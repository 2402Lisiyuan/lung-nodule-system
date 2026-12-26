import os
import shutil
import uuid
import traceback
import asyncio
import math
import re
import sqlite3
import hashlib
import json
import calendar
from datetime import datetime

import pandas as pd
import torch
from fastapi import FastAPI, Form, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from openai import AsyncOpenAI
from dotenv import load_dotenv

from model import load_model
from utils import (
    load_nifti,
    normalize_hu,
    physical_to_voxel,
    extract_patch_around_center,
    compute_nodule_volume
)

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

app = FastAPI(title="智影时序 API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
model = None
UPLOAD_DIR = "uploads"
DB_PATH = "lung_health.db"
os.makedirs(UPLOAD_DIR, exist_ok=True)


# ==========================================================
# 数据库
# ==========================================================

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE,
            password TEXT,
            role TEXT
        )
    ''')

    c.execute('''
        CREATE TABLE IF NOT EXISTS records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            date TEXT,
            risk_level TEXT,
            risk_prob REAL,
            volume_mm3 REAL
        )
    ''')

    c.execute('''
        CREATE TABLE IF NOT EXISTS diary_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            content TEXT NOT NULL,
            ai_feedback TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
    ''')

    def add_test_user(username, password, role):
        c.execute("SELECT * FROM users WHERE username=?", (username,))
        if not c.fetchone():
            hashed = hashlib.md5(password.encode()).hexdigest()
            c.execute(
                "INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                (username, hashed, role)
            )

    add_test_user("doctor", "doctor123", "doctor")
    add_test_user("patient", "patient123", "patient")

    conn.commit()
    conn.close()


init_db()


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# ==========================================================
# RAG 知识库
# ==========================================================

RAG_DOCUMENTS = [
    {"id": 1, "tag": "复查", "content": "Fleischner 2017指南：直径 6-8mm 的实性结节建议在 6-12 个月后复查 CT；直径 > 8mm 建议 3 个月后复查或 PET-CT。"},
    {"id": 2, "tag": "手术", "content": "Fleischner 2017指南：对于部分实性结节，若实性成分明显增加，或恶性风险极高且直径 > 15mm，建议胸外科评估手术指征。"},
    {"id": 3, "tag": "体积", "content": "临床共识：结节体积倍增时间（VDT）是评估良恶性的关键指标，恶性结节的 VDT 通常在 100-400 天之间。"},
    {"id": 4, "tag": "饮食", "content": "肺部健康饮食建议：多吃富含维生素C和抗氧化剂的新鲜蔬果（如西兰花、番茄、梨等），避免辛辣刺激、油腻食物，戒烟限酒。"},
    {"id": 5, "tag": "运动", "content": "肺结节患者可进行适度的有氧运动，如太极拳、慢走、游泳，每周3-5次，每次30分钟，避免剧烈憋气运动。"},
    {"id": 6, "tag": "挂号", "content": "如果您发现结节增长迅速或伴有咯血、胸痛症状，建议立刻前往三甲医院的【胸外科】或【呼吸内科】就诊。"},
    {"id": 7, "tag": "情绪", "content": "发现肺结节不要过度恐慌，90%以上的结节都是良性的。保持良好心态，规律作息，按医嘱复查即可。"}
]


def retrieve_rag_context(question: str) -> str:
    scored_docs = []

    for doc in RAG_DOCUMENTS:
        score = 0
        if doc["tag"] in question:
            score += 10
        for char in question:
            if char in doc["content"]:
                score += 0.1
        if score > 0:
            scored_docs.append((score, doc["content"]))

    scored_docs.sort(key=lambda x: x[0], reverse=True)
    top_docs = [doc[1] for doc in scored_docs[:2]]
    return "\n".join(top_docs) if top_docs else ""


# ==========================================================
# 模型加载
# ==========================================================

@app.on_event("startup")
def startup_event():
    global model
    weights_path = "pretrained_large.pth"

    try:
        if os.path.exists(weights_path):
            model = load_model(weights_path).to(device)
        else:
            model = load_model(None).to(device)
        model.eval()
        print(f"✅ 模型加载成功，使用设备: {device}")
    except Exception as e:
        print(f"❌ 模型加载失败: {e}")


# ==========================================================
# 登录、注册、历史记录
# ==========================================================

@app.post("/api/auth/login")
def login(
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form(...)
):
    hashed_pw = hashlib.md5(password.encode()).hexdigest()

    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM users WHERE username=? AND role=?",
        (username, role)
    )
    user = c.fetchone()
    conn.close()

    if user and user["password"] == hashed_pw:
        return {
            "status": "success",
            "user_id": user["id"],
            "username": user["username"],
            "role": user["role"]
        }

    raise HTTPException(status_code=401, detail="账号或密码错误")


@app.post("/api/auth/register")
def register(
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form(...)
):
    hashed_pw = hashlib.md5(password.encode()).hexdigest()

    conn = get_db()
    c = conn.cursor()

    try:
        c.execute(
            "INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
            (username, hashed_pw, role)
        )
        conn.commit()
        return {"status": "success", "message": "注册成功"}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="该账号已存在")
    finally:
        conn.close()


@app.get("/api/history")
def get_history(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM records WHERE user_id=? ORDER BY id DESC",
        (user_id,)
    )
    rows = c.fetchall()
    conn.close()

    return [
        {
            "id": r["id"],
            "date": r["date"],
            "risk_level": r["risk_level"],
            "risk_prob": r["risk_prob"],
            "volume_mm3": r["volume_mm3"]
        }
        for r in rows
    ]


@app.post("/api/history")
def add_history(
    user_id: int = Form(...),
    risk_level: str = Form(...),
    risk_prob: float = Form(...),
    volume_mm3: float = Form(...)
):
    conn = get_db()
    c = conn.cursor()
    date_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    c.execute(
        "INSERT INTO records (user_id, date, risk_level, risk_prob, volume_mm3) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, date_str, risk_level, risk_prob, volume_mm3)
    )

    conn.commit()
    conn.close()
    return {"status": "success"}


# ==========================================================
# 影像上传与预测
# ==========================================================

@app.post("/api/upload")
def upload_file(file: UploadFile = File(...)):
    try:
        file_extension = os.path.splitext(file.filename)[1]
        if file_extension == ".gz" and file.filename.endswith(".nii.gz"):
            file_extension = ".nii.gz"

        unique_filename = f"{uuid.uuid4().hex}{file_extension}"
        file_path = os.path.join(UPLOAD_DIR, unique_filename)

        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        return {
            "status": "success",
            "filename": unique_filename,
            "original_name": file.filename
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"文件上传失败: {str(e)}")


@app.post("/api/upload_annotations")
def upload_annotations(file: UploadFile = File(...)):
    try:
        df = pd.read_csv(file.file)
        annotations = {}

        for _, row in df.iterrows():
            uid = str(row["seriesuid"])
            if uid not in annotations:
                annotations[uid] = []

            annotations[uid].append({
                "coordX": float(row["coordX"]),
                "coordY": float(row["coordY"]),
                "coordZ": float(row["coordZ"]),
                "diameter_mm": float(row.get("diameter_mm", 0))
            })

        return {
            "status": "success",
            "annotations": annotations,
            "total": len(df)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"CSV解析失败: {str(e)}")


@app.post("/api/predict")
def predict(
    file_cur: str = Form(...),
    file_pri: str = Form(...),
    cur_coord_x: float = Form(...),
    cur_coord_y: float = Form(...),
    cur_coord_z: float = Form(...),
    pri_coord_x: float = Form(...),
    pri_coord_y: float = Form(...),
    pri_coord_z: float = Form(...),
    months: int = Form(...)
):
    try:
        path_cur = os.path.join(UPLOAD_DIR, file_cur)
        path_pri = os.path.join(UPLOAD_DIR, file_pri)

        if not os.path.exists(path_cur) or not os.path.exists(path_pri):
            raise HTTPException(status_code=404, detail="找不到 CT 文件")

        vol_cur, spacing_cur, affine_cur = load_nifti(path_cur)
        voxel_cur = physical_to_voxel(
            (cur_coord_x, cur_coord_y, cur_coord_z),
            affine_cur,
            vol_cur.shape
        )
        patch_cur = extract_patch_around_center(
            normalize_hu(vol_cur), voxel_cur, 64
        )
        vol_mm3, _ = compute_nodule_volume(patch_cur, spacing_cur)

        vol_pri, spacing_pri, affine_pri = load_nifti(path_pri)
        voxel_pri = physical_to_voxel(
            (pri_coord_x, pri_coord_y, pri_coord_z),
            affine_pri,
            vol_pri.shape
        )
        patch_pri = extract_patch_around_center(
            normalize_hu(vol_pri), voxel_pri, 64
        )

        patch_cur_t = torch.tensor(
            patch_cur, dtype=torch.float32
        ).unsqueeze(0).unsqueeze(0).to(device)

        patch_pri_t = torch.tensor(
            patch_pri, dtype=torch.float32
        ).unsqueeze(0).unsqueeze(0).to(device)

        time_t = torch.tensor(
            [[months / 12.0]], dtype=torch.float32
        ).to(device)

        with torch.no_grad():
            risk = model(patch_cur_t, patch_pri_t, time_t).item()

        if risk != risk:
            risk = 0.5

        risk_level = (
            "高风险" if risk >= 0.6
            else ("中风险" if risk >= 0.3 else "低风险")
        )

        return {
            "risk_prob": round(risk, 4),
            "risk_level": risk_level,
            "volume_mm3": round(vol_mm3, 2),
            "status": "success"
        }
    except Exception as e:
        traceback.print_exc()
        return {"status": "error", "message": str(e)}


# ==========================================================
# 大模型流式公共函数
# ==========================================================

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no"
}


async def stream_llm(prompt: str, fallback: str = "AI 服务暂时不可用，请稍后重试。"):
    if not DEEPSEEK_API_KEY:
        for ch in fallback:
            yield ch
            await asyncio.sleep(0.04)
        return

    client = AsyncOpenAI(
        api_key=DEEPSEEK_API_KEY,
        base_url="https://api.deepseek.com"
    )

    stream = await client.chat.completions.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        stream=True
    )

    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        content = getattr(delta, "content", None)
        if content:
            yield content
            await asyncio.sleep(0)


# ==========================================================
# 医生端 AI 解读
# ==========================================================

@app.post("/api/ai_explain")
async def ai_explain(
    risk_level: str = Form(...),
    risk_prob: float = Form(...),
    volume_mm3: float = Form(...),
    question: str = Form("")
):
    forbidden_keywords = ["开药", "吃什么药", "头孢", "确诊为", "包治"]
    for word in forbidden_keywords:
        if word in question:
            async def safety_response():
                msg = "⚠️ 系统安全提示：作为 AI 助手，我无法为您开具处方药或做出最终确诊。请遵从医嘱。\n\n"
                for ch in msg:
                    yield ch
                    await asyncio.sleep(0.02)

            return StreamingResponse(
                safety_response(),
                media_type="text/event-stream",
                headers=SSE_HEADERS
            )

    if not question:
        prompt = (
            f"你是一位拥有20年临床经验的胸外科主任医师。请根据以下 AI 影像分析结果，"
            f"生成一段通俗易懂的解读。\n"
            f"【结果】风险等级：{risk_level}，概率：{risk_prob * 100:.1f}%，体积：{volume_mm3} mm³。\n"
            f"【要求】不要过度引起恐慌，给出复查建议。字数150字左右。"
        )

        async def generate_basic():
            try:
                async for token in stream_llm(
                    prompt,
                    fallback=f"您好，该结节目前评估为【{risk_level}】。请不必过度焦虑，建议前往门诊。"
                ):
                    yield token
            except Exception as e:
                print("stream_llm error:", repr(e))
                yield "\n[系统提示] AI 休息中。"

            disclaimer = "\n\n---\n*⚕️ 免责声明：以上解读由 AI 生成，仅供参考。*"
            for ch in disclaimer:
                yield ch
                await asyncio.sleep(0.01)

        return StreamingResponse(
            generate_basic(),
            media_type="text/event-stream",
            headers=SSE_HEADERS
        )

    tool_result = None
    agent_status = ""
    rag_context = retrieve_rag_context(question)

    size_match = re.search(r'(\d+(?:\.\d+)?)\s*mm', question, re.IGNORECASE)
    if size_match:
        size_mm = float(size_match.group(1))
        calc_volume = (4 / 3) * math.pi * (size_mm / 2) ** 3
        tool_result = (
            f"患者假设结节直径为 {size_mm}mm，经内部数学工具计算，"
            f"其理论体积约为 {calc_volume:.1f} mm³。"
        )
        agent_status = "🛠️ **[Agent 决策]** 识别到尺寸参数，已自主调用【体积计算工具】...\n\n"

    async def generate_agent():
        if agent_status:
            for ch in agent_status:
                yield ch
                await asyncio.sleep(0.02)

        if rag_context:
            prefix = "📚 **[已检索到权威指南，回答基于 RAG 增强]**\n\n"
            for ch in prefix:
                yield ch
                await asyncio.sleep(0.02)

        prompt_parts = [
            f"当前患者肺结节评估为【{risk_level}】，实际体积 {volume_mm3} mm³。"
        ]

        if rag_context:
            prompt_parts.append(
                f"\n【权威指南参考】\n{rag_context}\n请优先基于指南回答。"
            )

        if tool_result:
            prompt_parts.append(f"\n【工具计算结果】\n{tool_result}")

        prompt_parts.append(
            f"\n患者提问：“{question}”\n请用专业、耐心、安抚的语气回答。不要给出绝对诊断。"
        )

        final_prompt = "\n".join(prompt_parts)

        try:
            async for token in stream_llm(final_prompt):
                yield token
        except Exception as e:
            print("stream_llm error:", repr(e))
            yield "\n[系统提示] 网络繁忙，AI 医生暂时休息。"

        disclaimer = (
            "\n\n---\n*⚕️ 免责声明：以上解读由人工智能大模型生成，"
            "仅供参考，不能替代专业医师诊断。*"
        )
        for ch in disclaimer:
            yield ch
            await asyncio.sleep(0.01)

    return StreamingResponse(
        generate_agent(),
        media_type="text/event-stream",
        headers=SSE_HEADERS
    )


# ==========================================================
# 患者端普通聊天、节气建议
# ==========================================================

@app.post("/api/patient_ai_chat")
async def patient_ai_chat(question: str = Form(...)):
    rag_context = retrieve_rag_context(question)

    prompt = f"""
    你是一位亲切的肺部健康管家。请用通俗易懂、极具人文关怀的语气回答患者的健康咨询。
    【医学知识库参考】：{rag_context if rag_context else '无'}
    患者提问：“{question}”
    要求：避免使用生涩的医学术语，给予患者心理安慰，不要开具处方药。
    """

    async def generate():
        try:
            async for token in stream_llm(
                prompt,
                fallback="您好，建议您保持良好心态，多吃润肺食物。如有不适请及时就医。"
            ):
                yield token
        except Exception as e:
            print("stream_llm error:", repr(e))
            yield "\n[系统提示] 健康管家暂时休息，请稍后再试。"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers=SSE_HEADERS
    )


# ==========================================================
# 患者端 AI 肺康日记本
# ==========================================================

@app.get("/api/diary/list")
def list_diaries(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT id, user_id, content, ai_feedback, created_at "
        "FROM diary_records WHERE user_id=? ORDER BY id DESC",
        (user_id,)
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.delete("/api/diary/{diary_id}")
def delete_diary(diary_id: int, user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "DELETE FROM diary_records WHERE id=? AND user_id=?",
        (diary_id, user_id)
    )
    deleted = c.rowcount
    conn.commit()
    conn.close()

    if deleted == 0:
        raise HTTPException(status_code=404, detail="日记不存在或无权删除")

    return {"status": "success", "deleted": deleted}


@app.post("/api/diary_analysis")
async def diary_analysis(
    diary_text: str = Form(...),
    user_id: int = Form(0)
):
    rag_context = retrieve_rag_context(diary_text)

    prompt = f"""
    你是一位温柔、专业的肺部健康管家。
    患者今天记录了自己的身体状况：“{diary_text}”。

    【医学知识库参考】：{rag_context if rag_context else '无'}

    请根据患者的描述，给出针对性的健康建议和情绪安抚。
    要求：
    1. 语气要温暖、亲切，像家人一样。
    2. 如果患者有轻微症状（如咳嗽），给一些生活小建议；如果症状严重，提醒及时就医。
    3. 避免使用过于专业的医学术语。
    4. 字数控制在 150 字左右。
    """

    conn = get_db()
    c = conn.cursor()
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    c.execute(
        "INSERT INTO diary_records (user_id, content, ai_feedback, created_at) "
        "VALUES (?, ?, ?, ?)",
        (user_id, diary_text, "", created_at)
    )
    diary_id = c.lastrowid
    conn.commit()
    conn.close()

    async def generate_diary():
        collected = []

        try:
            async for token in stream_llm(
                prompt,
                fallback=(
                    "看到您的日记啦，今天也要保持好心情哦！"
                    "如果有不舒服，记得多喝温水，注意休息。"
                )
            ):
                collected.append(token)
                yield token
        except Exception as e:
            print("diary stream error:", repr(e))
            fallback = "\n[系统提示] 日记管家暂时休息，请稍后再试。"
            for ch in fallback:
                collected.append(ch)
                yield ch
                await asyncio.sleep(0.01)
        finally:
            try:
                conn2 = get_db()
                c2 = conn2.cursor()
                c2.execute(
                    "UPDATE diary_records SET ai_feedback=? WHERE id=?",
                    ("".join(collected), diary_id)
                )
                conn2.commit()
                conn2.close()
            except Exception as e:
                print("diary save feedback error:", repr(e))

    return StreamingResponse(
        generate_diary(),
        media_type="text/event-stream",
        headers=SSE_HEADERS
    )


# ==========================================================
# 科普文章智能推荐
# ==========================================================

class RecommendReq(BaseModel):
    risk_level: str = "无记录"
    user_id: int = 0


@app.post("/api/recommend_knowledge")
async def recommend_knowledge(req: RecommendReq):
    if req.risk_level == "高风险":
        target_idx = 7
        rule_text = "您的最新评估显示风险较高，建议优先了解磨玻璃结节（GGO）的临床处理原则，避免过度恐慌。"
    elif req.risk_level == "中风险":
        target_idx = 3
        rule_text = "中风险结节需要密切关注，请重点阅读复查指南，了解何时需要立刻就医。"
    elif req.risk_level == "低风险":
        target_idx = 2
        rule_text = "低风险结节无需焦虑，90%以上都是良性。建议看看心理调适指南，放下包袱。"
    else:
        target_idx = 0
        rule_text = "您还没有评估记录。建议从饮食调养开始，三分治七分养，为肺部健康打好基础。"

    prompt = f"""
    患者当前的肺结节 AI 评估结果为：{req.risk_level}。
    系统初步建议他阅读第 {target_idx} 篇文章。
    请以“AI 健康管家”的口吻，结合他的风险等级，写一段 40-60 字的推荐语，语气要温暖、专业，引导他去阅读。
    """

    async def generate_rec():
        try:
            async for token in stream_llm(prompt, fallback=rule_text):
                yield token
        except Exception as e:
            print("recommend stream error:", repr(e))
            yield rule_text

    return StreamingResponse(
        generate_rec(),
        media_type="text/event-stream",
        headers=SSE_HEADERS
    )


# ==========================================================
# 患者端智能体 Patient Agent
# ==========================================================

AGENT_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no"
}

AGENT_TOOL_LABELS = {
    "get_latest_assessment": "查询最近一次评估记录",
    "get_trend": "对比最近两次评估变化",
    "get_recheck_plan": "计算下次复查计划",
    "calculate_nodule_volume": "计算结节理论体积",
    "search_medical_guidance": "检索医学指南与护理建议",
    "get_diary_history": "回顾最近 AI 肺康日记"
}


def _agent_sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _agent_get_rows(user_id: int, limit: int = 5):
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT id, date, risk_level, risk_prob, volume_mm3 "
        "FROM records WHERE user_id=? ORDER BY id DESC LIMIT ?",
        (user_id, limit)
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def _tool_latest_assessment(user_id: int):
    rows = _agent_get_rows(user_id, 1)
    if not rows:
        return {"found": False, "message": "暂无评估记录"}
    return {"found": True, **rows[0]}


def _tool_trend(user_id: int):
    rows = _agent_get_rows(user_id, 2)
    if not rows:
        return {"found": False, "message": "暂无评估记录"}

    if len(rows) == 1:
        return {
            "found": True,
            "enough_history": False,
            "latest": rows[0],
            "message": "目前只有 1 次评估记录，暂无法计算变化趋势"
        }

    latest, previous = rows[0], rows[1]
    delta = round(float(latest["risk_prob"]) - float(previous["risk_prob"]), 4)

    if delta > 0.02:
        direction = "上升"
    elif delta < -0.02:
        direction = "下降"
    else:
        direction = "基本稳定"

    return {
        "found": True,
        "enough_history": True,
        "latest": latest,
        "previous": previous,
        "delta_risk_prob": delta,
        "direction": direction
    }


def _tool_recheck_plan(user_id: int):
    rows = _agent_get_rows(user_id, 1)
    if not rows:
        return {"found": False, "message": "暂无评估记录"}

    latest = rows[0]
    risk = latest["risk_level"]
    months = {"高风险": 3, "中风险": 6, "低风险": 12}.get(risk, 12)

    try:
        base = datetime.strptime(str(latest["date"])[:10], "%Y-%m-%d")
    except Exception:
        base = datetime.now()

    total = base.month - 1 + months
    year = base.year + total // 12
    month = total % 12 + 1
    day = min(base.day, calendar.monthrange(year, month)[1])
    next_date = base.replace(year=year, month=month, day=day)
    days = (next_date.date() - datetime.now().date()).days

    return {
        "found": True,
        "risk_level": risk,
        "interval_months": months,
        "last_assessment_date": latest["date"],
        "next_recheck_date": next_date.strftime("%Y-%m-%d"),
        "days_remaining": max(days, 0),
        "is_overdue": days < 0,
        "basis": "高风险 3 个月、中风险 6 个月、低风险 12 个月的常规随访建议"
    }


def _tool_calculate_nodule_volume(diameter_mm):
    try:
        diameter = float(diameter_mm)
    except Exception:
        return {"ok": False, "message": "请提供有效的毫米数值"}

    if diameter <= 0 or diameter > 200:
        return {"ok": False, "message": "请输入 0~200mm 之间的直径"}

    radius = diameter / 2
    volume = (4 / 3) * math.pi * radius ** 3

    return {
        "ok": True,
        "diameter_mm": round(diameter, 2),
        "radius_mm": round(radius, 2),
        "volume_mm3": round(volume, 2),
        "formula": "V = 4/3 * pi * (d/2)^3"
    }


def _tool_search_medical_guidance(query: str):
    guidance = retrieve_rag_context(query or "")
    if not guidance:
        guidance = "建议戒烟、规律作息、适度运动，并按风险分层定期复查。"
    return {"query": query, "guidance": guidance}


def _tool_diary_history(user_id: int, limit: int = 5):
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT id, content, ai_feedback, created_at "
        "FROM diary_records WHERE user_id=? ORDER BY id DESC LIMIT ?",
        (user_id, limit)
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()

    if not rows:
        return {"found": False, "message": "还没有写下肺康日记"}

    return {
        "found": True,
        "count": len(rows),
        "diaries": rows
    }


def _execute_agent_tool(name: str, args: dict, user_id: int):
    args = args or {}

    if name == "get_latest_assessment":
        return _tool_latest_assessment(user_id)
    if name == "get_trend":
        return _tool_trend(user_id)
    if name == "get_recheck_plan":
        return _tool_recheck_plan(user_id)
    if name == "calculate_nodule_volume":
        return _tool_calculate_nodule_volume(args.get("diameter_mm"))
    if name == "search_medical_guidance":
        return _tool_search_medical_guidance(args.get("query", ""))
    if name == "get_diary_history":
        return _tool_diary_history(user_id)

    return {"ok": False, "message": f"未知工具：{name}"}


def _summarize_agent_tool(name: str, data: dict) -> str:
    if name == "get_latest_assessment":
        if not data.get("found"):
            return "暂无评估记录"
        return (
            f"{data.get('risk_level')} · 风险概率 "
            f"{float(data.get('risk_prob', 0)) * 100:.1f}% · "
            f"体积 {data.get('volume_mm3')} mm³ · {data.get('date')}"
        )

    if name == "get_trend":
        if not data.get("found"):
            return "暂无评估记录"
        if not data.get("enough_history"):
            return data.get("message", "目前只有一次评估记录")

        latest = data["latest"]
        previous = data["previous"]
        delta = abs(float(data.get("delta_risk_prob", 0))) * 100
        return (
            f"较上次风险{data.get('direction')}{delta:.1f}个百分点"
            f"（{previous.get('risk_level')} → {latest.get('risk_level')}）"
        )

    if name == "get_recheck_plan":
        if not data.get("found"):
            return "暂无评估记录"
        if data.get("is_overdue"):
            return f"建议尽快复查（原计划日期 {data.get('next_recheck_date')} 已到/已过）"
        return (
            f"建议 {data.get('next_recheck_date')} 前复查，"
            f"间隔 {data.get('interval_months')} 个月，"
            f"还剩 {data.get('days_remaining')} 天"
        )

    if name == "calculate_nodule_volume":
        if not data.get("ok"):
            return data.get("message", "体积计算失败")
        return f"直径 {data.get('diameter_mm')}mm 的理论体积约 {data.get('volume_mm3')} mm³"

    if name == "search_medical_guidance":
        text = data.get("guidance", "")
        return text[:100] + ("..." if len(text) > 100 else "")

    if name == "get_diary_history":
        if not data.get("found"):
            return data.get("message", "暂无日记记录")
        latest = data["diaries"][0]
        return (
            f"最近 {data.get('count', len(data['diaries']))} 篇日记；"
            f"最近一篇记录于 {latest.get('created_at')}：{str(latest.get('content', ''))[:40]}"
        )

    return "工具已执行"


def _fallback_agent_plan(question: str, user_id: int):
    q = question or ""
    steps = []

    def add(tool, args):
        if all(s["tool"] != tool for s in steps):
            steps.append({"tool": tool, "args": args})

    if any(k in q for k in ["最新", "最近", "报告", "风险", "概率", "评估", "结果", "我的结节"]):
        add("get_latest_assessment", {"user_id": user_id})

    if any(k in q for k in ["复查", "随访", "什么时候", "多久", "下次", "间隔"]):
        add("get_recheck_plan", {"user_id": user_id})

    if any(k in q for k in ["趋势", "变化", "上次", "对比", "进展", "发展"]):
        add("get_trend", {"user_id": user_id})

    size_match = re.search(r'(\d+(?:\.\d+)?)\s*mm', q, re.IGNORECASE)
    if size_match:
        add("calculate_nodule_volume", {"diameter_mm": float(size_match.group(1))})

    if any(k in q for k in ["日记", "记录过", "之前写", "回顾"]):
        add("get_diary_history", {"user_id": user_id})

    if not steps or any(k in q for k in ["饮食", "吃什么", "运动", "注意", "指南", "建议", "生活", "保养"]):
        add("search_medical_guidance", {"query": q})

    return {
        "goal": "根据患者问题调用工具，结合最新评估记录和肺康日记给出个体化健康管理建议",
        "steps": steps[:3],
        "planner": "rule"
    }


async def _build_patient_agent_plan(question: str, user_id: int):
    fallback = _fallback_agent_plan(question, user_id)

    if not DEEPSEEK_API_KEY:
        return fallback

    planner_prompt = f"""
你是患者端 AI 肺部健康助理的“规划器”。你需要判断回答问题前应该调用哪些工具。

可用工具：
1. get_latest_assessment：查询患者最近一次评估（风险等级、概率、体积、日期），参数 args 可为 {{"user_id": {user_id}}}
2. get_trend：比较最近两次评估的风险变化，参数 args 可为 {{"user_id": {user_id}}}
3. get_recheck_plan：根据风险等级和最近评估日期计算下次复查日期和剩余天数，参数 args 可为 {{"user_id": {user_id}}}
4. calculate_nodule_volume：根据直径计算球体理论体积，参数 args 为 {{"diameter_mm": 数值}}
5. search_medical_guidance：检索医学指南、饮食运动建议，参数 args 为 {{"query": "检索关键词"}}
6. get_diary_history：查询患者最近 5 篇 AI 肺康日记（记录内容、时间、AI 反馈），参数 args 可为 {{"user_id": {user_id}}}

用户问题：{question}
当前 user_id：{user_id}

只返回一个 JSON 对象，不要使用 Markdown 代码块，不要解释，格式必须是：
{{"goal":"本次回答目标","steps":[{{"tool":"工具名","args":{{}}}}]}}
最多选择 3 个工具，只使用上面列出的工具名。
"""

    try:
        client = AsyncOpenAI(
            api_key=DEEPSEEK_API_KEY,
            base_url="https://api.deepseek.com"
        )

        resp = await client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": "你是严谨的医疗 AI 规划器，只输出合法 JSON。"},
                {"role": "user", "content": planner_prompt}
            ],
            temperature=0.1
        )

        text = (resp.choices[0].message.content or "").strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        data = json.loads(text)

        steps = []
        for s in (data.get("steps") or []):
            name = s.get("tool")
            if name not in AGENT_TOOL_LABELS:
                continue

            args = s.get("args") or {}
            if not isinstance(args, dict):
                args = {}

            steps.append({"tool": name, "args": args})

        if not steps:
            return fallback

        return {
            "goal": data.get("goal") or fallback["goal"],
            "steps": steps[:3],
            "planner": "llm"
        }
    except Exception as e:
        print("agent planner fallback:", repr(e))
        return fallback


def _build_agent_final_prompt(question: str, tool_outputs: list):
    tool_text = []

    for item in tool_outputs:
        tool_text.append(
            f"【{item['label']}】\n{json.dumps(item['result'], ensure_ascii=False)}"
        )

    tool_context = "\n\n".join(tool_text) if tool_text else "未调用工具"

    return f"""
你是“智影时序 AI”的患者端肺部健康智能助理。
你可以基于工具查询结果，为患者解释肺结节风险评估、复查计划和健康管理建议。

【患者问题】
{question}

【智能体工具查询结果】
{tool_context}

【回答要求】
1. 优先基于工具查询结果回答，不要编造检查数据；
2. 如果存在最近评估结果，请用通俗语言解释风险等级、概率和体积；
3. 如果有复查计划，请明确下次复查日期和剩余天数；
4. 如果工具结果中包含最近的肺康日记，请结合日记内容回顾患者记录的症状、情绪和 AI 建议，并给出连续性的健康管理建议；
5. 给出温暖、可执行的健康管理建议，但不得开具处方药或做绝对诊断；
6. 语言通俗亲切，控制在 200 字以内；
7. 结尾加入一句“以上仅供健康管理参考，不能替代医生诊断”。
"""


def _build_agent_fallback_answer(question: str, tool_outputs: list) -> str:
    parts = ["您好，我是您的 AI 肺部健康助理。"]

    for item in tool_outputs:
        parts.append(f"{item['label']}：{item['summary']}。")

    parts.append(
        "以上仅供健康管理参考，不能替代医生诊断；如有明显不适请及时就医。"
    )
    return "\n".join(parts)


@app.post("/api/patient_agent")
async def patient_agent(
    question: str = Form(...),
    user_id: int = Form(0)
):
    async def event_stream():
        try:
            question_text = (question or "").strip()

            if not question_text:
                yield _agent_sse({"type": "error", "text": "请先输入问题"})
                return

            yield _agent_sse({
                "type": "status",
                "text": "🧠 正在理解您的问题并制定计划..."
            })

            plan = await _build_patient_agent_plan(question_text, user_id)

            plan_steps = [
                {"tool": s["tool"], "label": AGENT_TOOL_LABELS[s["tool"]]}
                for s in plan.get("steps", [])
            ]

            yield _agent_sse({
                "type": "plan",
                "goal": plan.get("goal", ""),
                "steps": plan_steps,
                "planner": plan.get("planner", "rule")
            })

            tool_outputs = []

            for step in plan.get("steps", []):
                name = step["tool"]
                args = step.get("args") or {}
                label = AGENT_TOOL_LABELS[name]

                if name == "search_medical_guidance" and not args.get("query"):
                    args["query"] = question_text

                yield _agent_sse({
                    "type": "tool_start",
                    "tool": name,
                    "label": label
                })

                data = _execute_agent_tool(name, args, user_id)
                summary = _summarize_agent_tool(name, data)

                tool_outputs.append({
                    "tool": name,
                    "label": label,
                    "result": data,
                    "summary": summary
                })

                yield _agent_sse({
                    "type": "tool_result",
                    "tool": name,
                    "summary": summary
                })

            yield _agent_sse({
                "type": "status",
                "text": "🧩 正在整合工具结果并生成回答..."
            })

            final_prompt = _build_agent_final_prompt(
                question_text, tool_outputs
            )

            if not DEEPSEEK_API_KEY:
                answer = _build_agent_fallback_answer(
                    question_text, tool_outputs
                )
                for ch in answer:
                    yield _agent_sse({"type": "token", "text": ch})
                    await asyncio.sleep(0.02)
            else:
                try:
                    client = AsyncOpenAI(
                        api_key=DEEPSEEK_API_KEY,
                        base_url="https://api.deepseek.com"
                    )

                    stream = await client.chat.completions.create(
                        model="deepseek-chat",
                        messages=[
                            {
                                "role": "system",
                                "content": "你是温暖、专业的患者端肺部健康助理。"
                            },
                            {"role": "user", "content": final_prompt}
                        ],
                        stream=True
                    )

                    async for chunk in stream:
                        if not chunk.choices:
                            continue

                        content = chunk.choices[0].delta.content
                        if content:
                            yield _agent_sse({
                                "type": "token",
                                "text": content
                            })
                            await asyncio.sleep(0)
                except Exception as e:
                    print("patient agent llm error:", repr(e))
                    answer = _build_agent_fallback_answer(
                        question_text, tool_outputs
                    )
                    for ch in answer:
                        yield _agent_sse({"type": "token", "text": ch})
                        await asyncio.sleep(0.02)

            yield _agent_sse({"type": "done"})
        except Exception as e:
            print("patient agent error:", repr(e))
            yield _agent_sse({"type": "error", "text": str(e)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers=AGENT_SSE_HEADERS
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000)