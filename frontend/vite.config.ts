import { fileURLToPath } from 'node:url'
import { readFileSync } from 'node:fs'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'
import { apiPrefix } from './config/api-prefix.ts'
import { theme, themeCss } from './config/theme.ts'
import { readSnapshot } from './src/modelPerformanceData.ts'

const frontendDirectory = fileURLToPath(new URL('.', import.meta.url))

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, frontendDirectory, ['VITE_', 'BACKEND_PROXY_TARGET'])
  const rootLoginFlag = loadEnv(mode, fileURLToPath(new URL('..', import.meta.url)), 'VITE_ENABLE_DEMO_LOGIN').VITE_ENABLE_DEMO_LOGIN
  const prefix = apiPrefix(env.VITE_API_BASE_URL)
  return {
    root: frontendDirectory,
    envDir: frontendDirectory,
    envPrefix: 'VITE_',
    define: !env.VITE_ENABLE_DEMO_LOGIN && rootLoginFlag !== undefined && mode !== 'test'
      ? {'import.meta.env.VITE_ENABLE_DEMO_LOGIN': JSON.stringify(rootLoginFlag)}
      : {},
    plugins: [
      react(),
      {
        name: 'validate-benchmark-publication',
        apply: 'build',
        buildStart() {
          try {
            const artifact = JSON.parse(readFileSync(new URL('./src/modelPerformanceSnapshot.json', import.meta.url), 'utf8'))
            if (readSnapshot(artifact).status !== 'invalid') return
          } catch {
            // Report the public artifact path without echoing its contents.
          }
          this.error('modelPerformanceSnapshot.json must contain a reviewed v1 or v2 aggregate, or null.')
        },
      },
      {
        name: 'application-theme',
        transformIndexHtml: {
          order: 'pre',
          handler: (html) => ({
            html: html.replace('__APP_NAME__', theme.brand.name),
            tags: [
              { tag: 'meta', attrs: { name: 'application-name', content: theme.brand.name }, injectTo: 'head' },
              { tag: 'meta', attrs: { name: 'description', content: theme.brand.description }, injectTo: 'head' },
              { tag: 'meta', attrs: { name: 'theme-color', content: theme.color.primary }, injectTo: 'head' },
              { tag: 'style', attrs: { id: 'app-theme' }, children: themeCss, injectTo: 'head' },
            ],
          }),
        },
      },
    ],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      fs: {
        deny: [
          '.env', '.env.*', '*.{crt,pem,key,p12,pfx,cer,der}', '.npmrc', '.yarnrc.yml', '**/.git/**',
          '**/backend/app/ai/eval/**', '**/backend/app/ai/logs/**', '**/dev/agent/evidence/**',
          '**/docs/ai/evaluation/judge_prompt.md',
        ],
      },
      proxy: {
        [`^${prefix}(?:/|$)`]: {
          target: env.BACKEND_PROXY_TARGET || 'http://127.0.0.1:8000',
          proxyTimeout: 110_000,
          timeout: 110_000,
          rewrite: (path) => path.slice(prefix.length),
        },
      },
    },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test-setup.ts'],
      clearMocks: true,
    },
  }
})
