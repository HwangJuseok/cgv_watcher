// design/tokens.json → src/styles/tokens.css (라이트/다크 CSS 변수). npm run tokens, 빌드 전에 자동 실행.
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const t = JSON.parse(readFileSync(resolve(here, '../../design/tokens.json'), 'utf8'))
const light = [], dark = []
for (const [k, v] of Object.entries(t.color)) {
  light.push(`  --${k}: ${v.light};`)
  dark.push(`    --${k}: ${v.dark};`)
}
const rest = []
for (const [k, v] of Object.entries(t.space)) rest.push(`  --space-${k}: ${v / 16}rem;`)
for (const [k, v] of Object.entries(t.font)) rest.push(`  --font-${k}: ${v.rem}rem;`, `  --weight-${k}: ${v.weight};`)
for (const [k, v] of Object.entries(t.radius)) rest.push(`  --radius-${k}: ${v}px;`)
for (const [k, v] of Object.entries(t.motion)) rest.push(`  --motion-${k}: ${v}ms;`)
const css = `/* 자동 생성 파일: design/tokens.json을 고친 뒤 npm run tokens. 직접 고치지 말 것. */
:root {
  color-scheme: light dark;
${light.join('\n')}
${rest.join('\n')}
}
@media (prefers-color-scheme: dark) {
  :root {
${dark.join('\n')}
  }
}
`
writeFileSync(resolve(here, '../src/styles/tokens.css'), css)
console.log('tokens.css 생성')
