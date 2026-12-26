// 统一接口前缀
// 本地开发：VITE_API_BASE_URL 为空，请求 /api/... 由 Vite 代理到 127.0.0.1:8000
// 线上部署：VITE_API_BASE_URL 为空，请求 /api/... 由 Nginx 转发到 127.0.0.1:8000
export const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

/**
 * 生成接口地址
 * @param {string} path 以 /api 开头的路径，例如 '/api/auth/login'
 */
export function apiUrl(path) {
  if (!path) return API_BASE
  if (!path.startsWith('/')) path = '/' + path
  return API_BASE + path
}