<template>
  <el-container :class="['layout-container', formStore.role === 'doctor' ? 'doctor-theme' : 'patient-theme']">
    <el-header class="top-header">
      <div class="header-content">
        <div class="logo">
          <span class="logo-icon">🫁</span>
          <span class="logo-text">智影时序 AI</span>
          <span class="role-tag">{{ formStore.role === 'doctor' ? '医生端' : '患者端' }}</span>
        </div>

        <el-menu :default-active="route.path" class="top-menu" mode="horizontal" router>
          <template v-if="formStore.role === 'doctor'">
            <el-menu-item index="/workbench"><el-icon><Monitor /></el-icon> 评估工作台</el-menu-item>
            <el-menu-item index="/history"><el-icon><Document /></el-icon> 历史档案</el-menu-item>
          </template>
          <template v-else>
            <el-menu-item index="/patient/home"><el-icon><House /></el-icon> 健康首页</el-menu-item>
            <el-menu-item index="/patient/report"><el-icon><Folder /></el-icon> 检查报告</el-menu-item>
            <el-menu-item index="/patient/knowledge"><el-icon><Reading /></el-icon> 健康科普</el-menu-item>
          </template>
          <el-menu-item index="/profile"><el-icon><User /></el-icon> 个人中心</el-menu-item>
        </el-menu>

        <div class="user-info">
          <el-avatar
            :size="34"
            :src="formStore.role === 'doctor'
              ? 'https://cube.elemecdn.com/0/88/03b0d39583f48206768a7534e55bcpng.png'
              : 'https://cube.elemecdn.com/3/7c/3ea6beec64369c2642b92c6726f1epng.png'"
          />
          <span class="user-name">{{ formStore.doctorName }}</span>
          <el-button type="danger" text size="small" @click="handleLogout">退出</el-button>
        </div>
      </div>
    </el-header>

    <el-main class="main-content">
      <router-view></router-view>
    </el-main>

    <div v-if="formStore.role === 'patient' && route.path !== '/login'">
      <el-button type="primary" circle class="float-ai-btn" @click="showAiChat = !showAiChat">
        <el-icon size="24"><ChatDotRound /></el-icon>
      </el-button>

      <div class="float-chat-box" v-show="showAiChat">
        <div class="chat-header">
          <span style="font-weight: 600; color: #0f172a; font-size: 15px;">
            🫁 AI 肺部健康助理Agent
          </span>
          <el-button link @click="showAiChat = false">✖</el-button>
        </div>

        <div class="agent-trace" v-if="agentSteps.length || agentStatus">
          <div class="trace-title">智能体努力思考中...</div>

          <div v-for="(step, idx) in agentSteps" :key="idx" class="trace-item">
            <template v-if="step.type === 'plan'">
              <div class="trace-plan">🧭 规划：{{ step.text }}</div>
            </template>
            <template v-else>
              <div class="trace-tool" :class="step.status">
                {{ step.status === 'done' ? '✅' : '🔧' }} {{ step.label }}
              </div>
              <div v-if="step.summary" class="trace-summary">{{ step.summary }}</div>
            </template>
          </div>

          <div v-if="agentStatus" class="trace-status">{{ agentStatus }}</div>
        </div>

        <div class="chat-history" v-html="renderedChat"></div>

        <div class="quick-questions">
          <span
            class="quick-q"
            v-for="q in patientQuickQuestions"
            :key="q"
            @click="askQuickQuestion(q)"
          >
            {{ q }}
          </span>
        </div>

        <div class="chat-input-area">
          <el-input
            v-model="patientQuestion"
            :placeholder="isListening ? '🎤 正在聆听，请说话...' : '例如：我的复查计划是什么？'"
            :disabled="isPatientTyping"
            @keyup.enter="askPatientAi"
          />
          <el-button
            :type="isListening ? 'danger' : 'default'"
            circle
            :icon="Microphone"
            :disabled="isPatientTyping"
            @click="toggleVoiceInput"
          />
          <el-button type="primary" @click="askPatientAi" :loading="isPatientTyping">
            发送
          </el-button>
        </div>
      </div>
    </div>
  </el-container>
</template>

<script setup>
import { Monitor, Document, House, Folder, Reading, ChatDotRound, User, Microphone } from '@element-plus/icons-vue'
import { useRoute, useRouter } from 'vue-router'
import { useFormStore } from '../stores/useFormStore'
import { ref, computed, onUnmounted, onMounted } from 'vue'
import { marked } from 'marked'
import { ElMessage } from 'element-plus'
import { apiUrl } from '../api'

const route = useRoute()
const router = useRouter()
const formStore = useFormStore()

const handleLogout = () => {
  formStore.logout()
  router.push('/login')
}

const showAiChat = ref(false)
const patientQuestion = ref('')
const chatText = ref('您好，我是您的 AI 健康助理，有什么可以帮您？\n\n')
const isPatientTyping = ref(false)
const renderedChat = computed(() => marked(chatText.value))

// 智能体过程展示
const agentSteps = ref([])
const agentStatus = ref('')

// 语音输入
const isListening = ref(false)
let recognition = null

if ('webkitSpeechRecognition' in window || 'SpeechRecognition' in window) {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition
  recognition = new SpeechRecognition()
  recognition.lang = 'zh-CN'
  recognition.continuous = false
  recognition.interimResults = false

  recognition.onstart = () => {
    isListening.value = true
  }

  recognition.onend = () => {
    isListening.value = false
  }

  recognition.onerror = (event) => {
    isListening.value = false
    if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
      ElMessage.error('麦克风权限被拒绝，请在浏览器地址栏允许麦克风访问')
    } else if (event.error === 'no-speech') {
      ElMessage.warning('没有检测到语音，请再试一次')
    } else {
      ElMessage.warning('语音识别失败，请重试或手动输入')
    }
  }

  recognition.onresult = (event) => {
    let transcript = ''
    for (let i = event.resultIndex; i < event.results.length; i++) {
      transcript += event.results[i][0].transcript
    }
    const text = transcript.trim()
    if (!text) return

    patientQuestion.value = text
    try {
      recognition.stop()
    } catch (e) {}
    askPatientAi()
  }
}

const toggleVoiceInput = () => {
  if (!recognition) {
    ElMessage.warning('当前浏览器不支持语音输入，请使用 Chrome / Edge 或手动输入')
    return
  }
  if (isPatientTyping.value) return

  if (isListening.value) {
    recognition.stop()
  } else {
    try {
      recognition.start()
    } catch (e) {
      isListening.value = false
      ElMessage.warning('语音识别启动失败，请稍后重试')
    }
  }
}

const handleOpenPatientAgent = (event) => {
  const q = event.detail?.question
  showAiChat.value = true

  if (q) {
    patientQuestion.value = q
    askPatientAi()
  }
}

onMounted(() => {
  window.addEventListener('open-patient-agent', handleOpenPatientAgent)
})

onUnmounted(() => {
  window.removeEventListener('open-patient-agent', handleOpenPatientAgent)

  if (recognition) {
    try {
      recognition.stop()
    } catch (e) {}
  }
})

const patientQuickQuestions = [
  '我的最新风险评估怎么样？',
  '我下次什么时候复查？',
  '最近的风险有变化吗？',
  '10mm 结节体积大概多大？'
]

const askQuickQuestion = (q) => {
  if (isPatientTyping.value) return
  patientQuestion.value = q
  askPatientAi()
}

const handleAgentEvent = (evt) => {
  if (!evt || !evt.type) return

  if (evt.type === 'status') {
    agentStatus.value = evt.text || ''
    return
  }

  if (evt.type === 'plan') {
    const planned = (evt.steps || []).map(s => s.label).join(' → ')
    const text = `${evt.goal || '制定工具调用计划'}${planned ? '：' + planned : ''}`
    agentSteps.value.push({ type: 'plan', text })
    agentStatus.value = ''
    return
  }

  if (evt.type === 'tool_start') {
    agentSteps.value.push({
      type: 'tool',
      tool: evt.tool,
      label: evt.label || evt.tool,
      status: 'running',
      summary: ''
    })
    return
  }

  if (evt.type === 'tool_result') {
    const step = [...agentSteps.value].reverse().find(
      s => s.type === 'tool' && s.tool === evt.tool && s.status === 'running'
    )
    if (step) {
      step.status = 'done'
      step.summary = evt.summary || ''
    }
    return
  }

  if (evt.type === 'token') {
    chatText.value += evt.text || ''
    return
  }

  if (evt.type === 'error') {
    chatText.value += `\n[系统提示] ${evt.text || '智能体暂时不可用'}\n`
    return
  }

  if (evt.type === 'done') {
    agentStatus.value = ''
  }
}

const askPatientAi = async () => {
  if (isPatientTyping.value) return
  if (!patientQuestion.value.trim()) return

  const q = patientQuestion.value.trim()
  chatText.value += `\n\n**👤 您：** ${q}\n\n**🫁 助理：**\n`
  patientQuestion.value = ''

  agentSteps.value = []
  agentStatus.value = ''
  isPatientTyping.value = true

  const formData = new FormData()
  formData.append('question', q)
  formData.append('user_id', formStore.userId || 0)

  try {
    const response = await fetch(apiUrl('/api/patient_agent'), {
      method: 'POST',
      body: formData,
      headers: { Accept: 'text/event-stream' }
    })

    if (!response.ok) {
      const errorText = await response.text().catch(() => '')
      throw new Error(`智能体响应异常 (${response.status}) ${errorText}`)
    }

    if (!response.body) throw new Error('当前浏览器不支持流式响应')

    const reader = response.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''

    const drainEvents = () => {
      let sepIndex
      while ((sepIndex = buffer.indexOf('\n\n')) !== -1) {
        const frame = buffer.slice(0, sepIndex)
        buffer = buffer.slice(sepIndex + 2)

        for (const line of frame.split('\n')) {
          if (!line.startsWith('data:')) continue
          const jsonText = line.slice(5).trim()
          if (!jsonText) continue
          try {
            handleAgentEvent(JSON.parse(jsonText))
          } catch (e) {
            console.warn('SSE parse error:', jsonText)
          }
        }
      }
    }

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      drainEvents()
    }

    buffer += decoder.decode()
    drainEvents()
  } catch (error) {
    console.error(error)
    chatText.value += `\n[系统提示] 智能体连接失败：${error.message || '请稍后重试'}\n`
  } finally {
    isPatientTyping.value = false
    agentStatus.value = ''
  }
}
</script>

<style scoped>
/* ================= 背景主题 ================= */
.layout-container {
  position: relative;
  height: 100vh;
  overflow: hidden;
  background: linear-gradient(135deg, #eaf7ff 0%, #dff5f4 45%, #e6efff 100%);
}

.layout-container::before {
  content: '';
  position: absolute;
  inset: -18%;
  z-index: 0;
  pointer-events: none;
  background:
    radial-gradient(circle at 16% 20%, rgba(56, 189, 248, 0.30), transparent 30%),
    radial-gradient(circle at 84% 16%, rgba(45, 212, 191, 0.24), transparent 28%),
    radial-gradient(circle at 72% 86%, rgba(129, 140, 248, 0.16), transparent 32%);
  filter: blur(18px);
  animation: breathBg 18s ease-in-out infinite alternate;
}

.layout-container::after {
  content: '';
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  background-image: radial-gradient(rgba(2, 132, 199, 0.08) 1px, transparent 1.2px);
  background-size: 28px 28px;
  mask-image: radial-gradient(circle at center, black 18%, transparent 82%);
  -webkit-mask-image: radial-gradient(circle at center, black 18%, transparent 82%);
}

/* 医生端：冷静、专业、可信赖的肺域蓝青 */
.layout-container.doctor-theme {
  background: linear-gradient(135deg, #eaf6ff 0%, #dcefff 45%, #e3f4ff 100%);
}

.layout-container.doctor-theme::before {
  background:
    radial-gradient(circle at 16% 20%, rgba(14, 165, 233, 0.30), transparent 30%),
    radial-gradient(circle at 85% 18%, rgba(59, 130, 246, 0.20), transparent 28%),
    radial-gradient(circle at 68% 86%, rgba(56, 189, 248, 0.18), transparent 32%);
}

/* 患者端：温暖、舒缓、呼吸感更强的青绿 */
.layout-container.patient-theme {
  background: linear-gradient(135deg, #ebfaf6 0%, #e2f5fb 45%, #e6f1ff 100%);
}

.layout-container.patient-theme::before {
  background:
    radial-gradient(circle at 16% 22%, rgba(45, 212, 191, 0.28), transparent 30%),
    radial-gradient(circle at 84% 16%, rgba(56, 189, 248, 0.22), transparent 28%),
    radial-gradient(circle at 70% 86%, rgba(52, 211, 153, 0.16), transparent 32%);
}

/* 保证内容压在背景光效之上 */
.layout-container > .top-header,
.layout-container > .main-content {
  position: relative;
  z-index: 1;
}

/* 呼吸感背景动画 */
@keyframes breathBg {
  0% {
    transform: translate3d(0, 0, 0) scale(1);
  }
  100% {
    transform: translate3d(2%, 1.5%, 0) scale(1.06);
  }
}

@media (prefers-reduced-motion: reduce) {
  .layout-container::before {
    animation: none;
  }
}

.main-content :deep(.soft-card) {
  background: rgba(255, 255, 255, 0.88);
  backdrop-filter: blur(14px);
  border-color: rgba(255, 255, 255, 0.75);
}


.top-header {
  background: rgba(255, 255, 255, 0.85);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid rgba(0, 0, 0, 0.05);
  box-shadow: 0 4px 20px rgba(15, 23, 42, 0.03);
  padding: 0;
  z-index: 100;
  position: sticky;
  top: 0;
}
.header-content {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 100%;
  max-width: 1400px;
  margin: 0 auto;
  padding: 0 32px;
}
.logo { display: flex; align-items: center; gap: 12px; }
.logo-icon { font-size: 24px; }
.logo-text { font-size: 20px; font-weight: 700; color: #0f172a; letter-spacing: -0.5px; }
.role-tag { font-size: 12px; background: #e0f2fe; color: #0284c7; padding: 2px 10px; border-radius: 20px; font-weight: 600; }
.top-menu { border-bottom: none; flex: 1; justify-content: center; background: transparent; }
:deep(.el-menu--horizontal > .el-menu-item) {
  border-bottom: none; height: 40px; line-height: 40px; margin: 12px 8px;
  font-size: 15px; font-weight: 500; color: #64748b; border-radius: 10px; transition: all 0.2s;
}
:deep(.el-menu--horizontal > .el-menu-item:hover) { background-color: #f1f5f9; color: #0f172a; }
:deep(.el-menu--horizontal > .el-menu-item.is-active) { color: #0284c7; background-color: #f0f9ff; font-weight: 600; }
.user-info { display: flex; align-items: center; gap: 12px; }
.user-name { font-size: 14px; font-weight: 500; color: #1e293b; }
.main-content { padding: 32px 40px; max-width: 1600px; margin: 0 auto; width: 100%; box-sizing: border-box; }

.float-ai-btn {
  position: fixed; right: 40px; bottom: 40px; width: 60px; height: 60px;
  box-shadow: 0 8px 24px rgba(14, 165, 233, 0.4); z-index: 1000;
  background: linear-gradient(135deg, #0ea5e9, #0284c7); border: none;
}
.float-chat-box {
  position: fixed; right: 40px; bottom: 120px; width: 400px; height: 600px; z-index: 1000;
  display: flex; flex-direction: column; background: rgba(255, 255, 255, 0.95);
  backdrop-filter: blur(20px); border: 1px solid rgba(255, 255, 255, 0.5);
  box-shadow: 0 20px 40px rgba(0, 0, 0, 0.1); border-radius: 20px; overflow: hidden;
}
.chat-header { padding: 16px 20px; border-bottom: 1px solid #f1f5f9; display: flex; justify-content: space-between; align-items: center; }

.agent-trace {
  margin: 10px 14px 0;
  padding: 10px 12px;
  background: #f0f9ff;
  border: 1px solid #bae6fd;
  border-radius: 12px;
  max-height: 150px;
  overflow-y: auto;
  font-size: 12px;
  color: #334155;
}
.trace-title { font-weight: 600; color: #0284c7; margin-bottom: 6px; }
.trace-item { margin-top: 6px; }
.trace-plan { color: #0369a1; line-height: 1.5; }
.trace-tool { font-weight: 600; line-height: 1.5; }
.trace-tool.running { color: #0ea5e9; }
.trace-tool.done { color: #16a34a; }
.trace-summary { color: #475569; margin: 2px 0 0 18px; line-height: 1.4; }
.trace-status { color: #0284c7; margin-top: 6px; }

.chat-history {
  flex: 1; min-height: 0; overflow-y: auto; font-size: 14px; line-height: 1.6;
  padding: 16px 20px; color: #334155;
}
.chat-history :deep(p) { margin-top: 0; margin-bottom: 10px; }
.chat-history :deep(strong) { color: #0284c7; }

.quick-questions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 8px 14px 0;
}
.quick-q {
  font-size: 11px;
  color: #0284c7;
  background: #f0f9ff;
  border: 1px solid #bae6fd;
  border-radius: 14px;
  padding: 4px 8px;
  cursor: pointer;
  transition: all 0.2s;
}
.quick-q:hover { background: #e0f2fe; transform: translateY(-1px); }

.chat-input-area {
  padding: 12px 14px 14px;
  border-top: 1px solid #f1f5f9;
  display: flex; gap: 10px; background: white;
}
</style>