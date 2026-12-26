# 🫁 智影时序 AI - 肺结节全周期智能随访平台

面向肺结节筛查、随访与健康管理场景的全栈 Web 系统。平台基于双时相 3D CNN 对结节进行时序风险量化，并结合 DeepSeek 大语言模型、轻量级 RAG 与 Tool-Using Agent，为医生和患者提供从“影像评估”到“长期健康管理”的完整闭环。

## 在线体验

- **在线地址**：**[http://182.92.133.33/](http://182.92.133.33/)**
- **医生端账号**：`doctor` / 密码：`doctor123`
- **患者端账号**：`patient` / 密码：`patient123`

> 建议使用 Chrome 或 Edge 浏览器；语音输入与文章朗读等浏览器能力在 HTTPS 或 localhost 环境下体验更完整。

---

## 项目简介

肺结节随访的难点不仅在于单次 CT 的良恶性判断，还在于结节的长期动态演化，以及患者面对“肺结节”诊断时的焦虑和随访依从性问题。

本项目将时序深度学习与生成式 AI 结合：

1. **风险量化**：基于当前 CT、历史 CT 及时间间隔，使用双路 3D CNN 输出结节 3 年恶性风险概率与体积；
2. **可解释解读**：通过 DeepSeek 大模型将风险结果转化为通俗易懂的医学解释；
3. **可信增强**：使用轻量级 RAG 检索本地医学指南片段，提升回答的医学依据；
4. **Agent 工作流**：患者端悬浮智能体可自主规划、调用个人评估、趋势、复查计划、体积计算、医学指南与日记等工具；
5. **全周期关怀**：医生端聚焦高效评估与报告，患者端提供复查倒计时、AI 肺康日记本、节气养护、科普检索与语音交互。

---

## 核心功能

### 医生端

- 双时相 CT 影像上传（`.nii` / `.nii.gz` / `.mhd`）
- 物理坐标输入、CSV 标注导入与自动匹配
- 一键填充演示参数，便于快速体验评估流程
- 3D CNN 风险预测：风险等级、风险概率、结节体积
- ECharts 风险演化趋势图
- DeepSeek 流式 AI 解读、思考状态动画与 Markdown 渲染
- 快捷追问：如“10mm 结节风险与体积”自动触发体积计算工具
- 轻量 RAG 检索：引用 Fleischner 指南等本地医学文档
- 3D 结节形态示意弹窗（CSS 可视化）
- 打印 / 导出 PDF 报告
- 历史评估记录查询

### 患者端

- 健康首页：农历与二十四节气日历、节气养生指南
- 复查倒计时：根据最近一次评估的风险等级自动推算
- AI 节气管家：按选中日期和节气流式生成个性化养护建议
- AI 肺康日记与日记本：
  - 记录每日症状与感受，AI 给出安抚与保健建议
  - 日记和 AI 建议自动保存到 SQLite
  - 手风琴式历史记录，支持查看全文、查看 AI 建议、删除
  - “让 AI 回顾日记”自动打开悬浮智能体，总结近期症状与建议
- 健康科普：
  - 按风险等级智能推荐并高亮科普文章
  - 关键词搜索、分类筛选
  - 文章语音朗读（TTS）
  - 阅读文章后可直接向 AI 助理追问
- 右下角悬浮智能体 Patient Agent：
  - 语音输入提问、快捷问题
  - 自主规划并调用 6 类工具
  - 实时展示“规划 → 工具调用 → 结果摘要 → 回答”的完整工作过程
  - SSE 流式输出回答

### AI 技术亮点

- **双路时序 3D CNN**：同时输入当前 CT Patch、先前 CT Patch 与时间间隔
- **SSE 流式输出**：DeepSeek 通过 `AsyncOpenAI` 异步流式返回，前端以 `ReadableStream` + `TextDecoder` 逐块渲染
- **轻量级 RAG**：本地医学指南文档块 + 关键词/字符重合度打分，Top-2 片段注入 Prompt
- **规划型 Patient Agent**：DeepSeek Planner 输出 JSON 工具计划，Tool Executor 执行白名单工具；异常时自动回退到规则规划器
- **Agent 工具**：
  - `get_latest_assessment`：查询最近一次评估记录
  - `get_trend`：对比最近两次评估变化
  - `get_recheck_plan`：按风险等级计算下次复查日期
  - `calculate_nodule_volume`：根据直径计算结节理论体积
  - `search_medical_guidance`：检索本地医学指南
  - `get_diary_history`：读取最近 5 篇 AI 肺康日记
- **AI 安全**：违禁词拦截（医生端解读不开放处方药/确诊）、处方与诊断约束、免责声明、异常兜底

---

## 技术栈

| 层级 | 技术 |
| :--- | :--- |
| 前端 | Vue 3 (Composition API)、Vite、Element Plus、Pinia、Vue Router、ECharts、marked、lunar-javascript、Web Speech API、SpeechSynthesis |
| 后端 | Python 3.9+、FastAPI、Uvicorn、SQLite3 |
| AI | DeepSeek API、AsyncOpenAI、SSE、轻量级 RAG、LLM Planner + Tool Executor Agent |
| 算法 | PyTorch、SimpleITK、NumPy、Pandas、3D CNN |
| 部署 | Docker、Nginx、阿里云 ECS（Ubuntu 22.04） |

---

## 项目结构

```text
lung_nodule_system/
├── backend/                     # FastAPI 后端服务
│   ├── main.py                  # API、AI 流式、RAG、Agent、日记接口
│   ├── model.py                 # 双路 3D CNN 网络结构
│   ├── utils.py                 # 影像读取与预处理
│   ├── viz3d.py                 # 3D 可视化辅助模块
│   ├── pretrained_large.pth     # 模型权重
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/                    # Vue 3 前端
│   ├── src/
│   │   ├── api.js               # 统一接口地址封装
│   │   ├── utils/               # 流式读取等工具
│   │   ├── layouts/MainLayout.vue   # 顶部导航、患者端悬浮智能体
│   │   ├── components/          # WorkbenchForm / RiskReport / AiDoctorChat
│   │   ├── stores/useFormStore.js   # Pinia 全局状态
│   │   └── views/               # 登录、医生端工作台、患者端页面
│   ├── .env.development
│   ├── .env.production
│   └── package.json
├── requirements.txt
└── README.md
```

---

## 本地运行

### 环境要求

- Python 3.9+
- Node.js 18+
- npm
- 建议使用 Chrome / Edge 浏览器

### 1. 启动后端

```powershell
cd E:\lung_nodule_system
.\.venv\Scripts\Activate.ps1

cd backend
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

如未配置虚拟环境，也可直接运行：

```powershell
cd E:\lung_nodule_system\backend
..\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

后端地址：

- API：`http://127.0.0.1:8000`
- Swagger 文档：`http://127.0.0.1:8000/docs`

### 2. 配置后端环境变量

在 `backend/` 目录下创建 `.env` 文件（该文件已被 `.gitignore` 忽略，不应提交到 Git）：

```env
DEEPSEEK_API_KEY=你的DeepSeek_API_Key
```

> 不配置 `DEEPSEEK_API_KEY` 时，系统会使用本地模拟回复；要体验完整 AI 流式输出、Patient Agent 规划与工具结果自然语言回答，请配置有效 Key。

### 3. 启动前端

```powershell
cd E:\lung_nodule_system\frontend
npm install
npm run dev
```

访问：

```text
http://localhost:5173
```

### 4. 本地与线上接口配置

- 本地开发：`frontend/vite.config.js` 中 `/api` 代理到 `http://127.0.0.1:8000`
- 线上部署：Nginx 将 `/api/` 反向代理到后端 8000 端口
- `frontend/.env.development` 与 `.env.production` 中的 `VITE_API_BASE_URL` 留空，前端统一通过相对路径 `/api/...` 访问
- 后端返回 `StreamingResponse`，Nginx 需配置 `proxy_buffering off`、`proxy_cache off`、`proxy_read_timeout`，避免流式输出变成一次性返回

### 5. 默认测试账号

| 角色 | 账号 | 密码 |
| :--- | :--- | :--- |
| 医生端 | `doctor` | `doctor123` |
| 患者端 | `patient` | `patient123` |

---

## 后端主要 API

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| POST | `/api/auth/login` | 登录 |
| POST | `/api/auth/register` | 注册 |
| GET | `/api/history` | 查询评估历史 |
| POST | `/api/history` | 新增评估记录 |
| POST | `/api/upload` | 上传 CT 影像 |
| POST | `/api/upload_annotations` | 上传 CSV 标注 |
| POST | `/api/predict` | 双时相 3D CNN 风险预测 |
| POST | `/api/ai_explain` | 医生端 AI 流式解读与规则 Agent |
| POST | `/api/patient_ai_chat` | 患者端普通 AI 对话 / 节气建议 |
| POST | `/api/diary_analysis` | 提交 AI 肺康日记并流式返回建议 |
| GET | `/api/diary/list` | 查询当前用户日记历史 |
| DELETE | `/api/diary/{diary_id}` | 删除当前用户的某篇日记 |
| POST | `/api/recommend_knowledge` | 基于风险等级的科普推荐语 |
| POST | `/api/patient_agent` | 患者端规划型 Agent（SSE 事件流） |

---

## 部署说明

后端在阿里云 ECS 上通过 Docker 部署，前端构建产物由 Nginx 托管。容器内 Uvicorn 监听 `0.0.0.0:8000`，宿主机映射到 `127.0.0.1:8000`，再由 Nginx 代理 `/api/`。

Nginx SSE 关键配置：

```nginx
location /api/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_buffering off;
    proxy_request_buffering off;
    proxy_cache off;
    proxy_read_timeout 300s;
}
```

后端环境变量通过容器运行时注入；`uploads/` 挂载到宿主机持久化保存。数据库包含用户、评估记录和 AI 肺康日记记录。

---

## 数据与安全说明

- 不要将 `backend/.env`、API Key、`lung_health.db`、`uploads/` 等敏感或用户数据提交到代码仓库；
- 前端 `.env.development` / `.env.production` 仅保留空的 `VITE_API_BASE_URL=`，不含密钥；
- AI 输出仅用于健康管理参考，不能替代执业医师诊断；
- 患者端日记接口按 `user_id` 过滤与校验，防止越权查看或删除；
- 语音识别与 TTS 使用浏览器 Web Speech API，在非 HTTPS/非 localhost 环境可能受浏览器权限限制。

---

## 团队信息

- **团队名称**：博源铭志队
- **团队成员**：李同学、王同学、邓同学
