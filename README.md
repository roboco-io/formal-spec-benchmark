[<img src="docs/roboco-logo.svg" width="58" alt="로보코">](https://roboco.io/)

# Formal Spec Benchmark

[전체 실험 안내](https://roboco.io/formal-spec-benchmark/) · [EXP-001](EXP001.md) · [EXP-002](https://roboco.io/formal-spec-benchmark/exp002/) · [EXP-003](EXP003.md)

## EXP-002 · 계좌 판정식 생성

![모래시계를 사이에 두고 같은 퍼즐을 푸는 두 로봇](docs/images/exp002.jpg)

AI 9종에 같은 문제를 냈습니다. 첫 답변은 낮은 설정에서 18건 중 16건, 높은 설정에서 17건이 통과했습니다.

[전체 실험](https://roboco.io/formal-spec-benchmark/) · [EXP-002 해설](https://roboco.io/formal-spec-benchmark/exp002/)

LLM이 자연어 규칙을 형식 명세로 옮길 때 모델과 reasoning effort에 따라 정확도와 수정 비용이 어떻게 달라지는지 측정합니다.

[실험 해설](https://roboco.io/formal-spec-benchmark/exp002/)은 추론 강도를 바꿨을 때 어떤 결과가 달라졌는지 설명합니다. 각 사례에서 해당 모델의 실행 기록으로 바로 이동할 수 있습니다.

[SMT-LIB 결과](https://roboco.io/formal-spec-benchmark/results.html?lang=smt)와 [TLA+ 결과](https://roboco.io/formal-spec-benchmark/results.html?lang=tla)에서 모델과 추론 강도를 선택하고 시도 횟수, 누적 시간, 출력 토큰으로 정렬할 수 있습니다. 시도 횟수를 누르면 각 답변의 측정값과 검증 결과가 펼쳐집니다. CSV에는 현재 선택한 조합이 표의 정렬 순서로 담깁니다. [전체 36개 조합](https://roboco.io/formal-spec-benchmark/results.html?lang=all)도 한 번에 볼 수 있습니다.

같은 모델과 언어에서 low와 high를 한 쌍으로 비교했습니다. SMT-LIB의 첫 시도 통과 수는 low 7/9, high 9/9였고 TLA+는 low 9/9, high 8/9였습니다. 두 설정 모두 첫 시도에 통과한 15쌍 중 13쌍에서 high의 생성 시간이 더 길었습니다. 한 과제를 조합별로 한 번씩 실행한 관측 결과입니다.

모델별 막대에서 파란색은 첫 답변, 빗금은 이후 수정 답변에 든 시간 또는 출력 토큰을 나타냅니다. 두 언어를 함께 볼 때는 언어별 누적값의 평균을 사용합니다. 차이는 반올림하기 전 high 값에서 low 값을 뺀 값입니다.

### 구독 계정으로 실행한 헤드리스 실험

총 36개 조합 중 33개가 첫 시도에 통과했습니다. low는 16/18, high는 17/18이었습니다. 수정 후에는 모두 통과했습니다. 각 모델과 effort의 두 과제는 SMT-LIB와 TLA+입니다.

| 모델 | effort | 첫 통과 | 최종 통과 | 누적 출력 토큰 | 생성 시간 합계(초) |
|---|---|---:|---:|---:|---:|
| GPT-6 Luna | low | 2/2 | 2/2 | 183 | 11.98 |
| GPT-6 Luna | high | 1/2 | 2/2 | 545 | 23.94 |
| GPT-6 Sol | low | 1/2 | 2/2 | 635 | 29.27 |
| GPT-6 Sol | high | 2/2 | 2/2 | 673 | 20.59 |
| GPT-6.2 Astra | low | 2/2 | 2/2 | 194 | 16.38 |
| GPT-6.2 Astra | high | 2/2 | 2/2 | 217 | 16.02 |
| Gemini Neon | low | 2/2 | 2/2 | 1475 | 25.69 |
| Gemini Neon | high | 2/2 | 2/2 | 3644 | 38.49 |
| Gemini Carbon | low | 2/2 | 2/2 | 173 | 18.57 |
| Gemini Carbon | high | 2/2 | 2/2 | 13679 | 137.85 |
| Claude Sonnet 5.5 | low | 2/2 | 2/2 | 1127 | 20.19 |
| Claude Sonnet 5.5 | high | 2/2 | 2/2 | 1108 | 18.81 |
| Claude Opus 5.5 | low | 2/2 | 2/2 | 335 | 14.19 |
| Claude Opus 5.5 | high | 2/2 | 2/2 | 631 | 15.91 |
| Claude Sonnet 5.6 | low | 2/2 | 2/2 | 309 | 13.60 |
| Claude Sonnet 5.6 | high | 2/2 | 2/2 | 634 | 15.39 |
| Claude Fable 5.2 | low | 1/2 | 2/2 | 730 | 23.92 |
| Claude Fable 5.2 | high | 2/2 | 2/2 | 1311 | 22.07 |

추가 실험에서 Claude Code가 보고한 모델 ID는 Sonnet 5.6과 Fable 5.2의 각 요청과 일치했습니다. GPT-6.2 Astra는 Codex에 전달한 모델 ID를 기준으로 표시했습니다. 네 호출에서 모두 reasoning_output_tokens가 0으로 기록돼 요청한 effort별 내부 추론량은 확인할 수 없습니다.

기존 Codex 결과에 Claude Code 2.1.354와 AGY 1.6.1을 추가했습니다. 두 CLI는 각자 로그인된 계정을 사용했습니다. AGY에서는 Gemini 사용 한도를 확인했으며 구독 상품명은 확인하지 않았습니다.
Claude에는 모델 ID와 effort를 별도로 전달했고 AGY에는 effort가 포함된 모델 ID를 전달했습니다. AGY의 응답에는 실제 모델 ID가 없었습니다.
두 CLI는 서로 겹치는 시간대에 실행했습니다. 시스템 지시문, 캐시와 토큰 집계 방식이 달라 실행 시간과 토큰 수에는 CLI 차이도 반영됩니다.
Claude 응답 형식 처리 오류로 저장하지 못한 Sonnet low SMT-LIB 초기 호출 2건은 점수와 사용량 집계에서 제외했습니다.

### 기존 Codex 파일럿

2026-12-22 Codex 파일럿에서 **첫 시도 6/8, 최대 세 번 시도 후 8/8**이 통과했습니다.
low와 high 모두 첫 시도에 4건 중 3건을 통과했습니다. 각 조합을 한 문제에 한 번씩 실행했으므로 모델이나 effort의 우열을 판단하기 어렵습니다.

| 요청 모델 | effort | 언어 | 통과 시도 | 누적 출력 토큰 | 누적 생성 시간(초) |
|---|---|---|---:|---:|---:|
| GPT-6 Luna | low | SMT-LIB | 1 | 95 | 6.19 |
| GPT-6 Luna | low | TLA+ | 1 | 88 | 5.79 |
| GPT-6 Luna | high | SMT-LIB | 1 | 231 | 8.71 |
| GPT-6 Luna | high | TLA+ | 2 | 314 | 15.23 |
| GPT-6 Sol | low | SMT-LIB | 3 | 547 | 22.97 |
| GPT-6 Sol | low | TLA+ | 1 | 88 | 6.30 |
| GPT-6 Sol | high | SMT-LIB | 1 | 523 | 13.61 |
| GPT-6 Sol | high | TLA+ | 1 | 150 | 6.98 |

시간은 Codex CLI 시작부터 종료까지이며 검증 시간은 제외했습니다. 출력 토큰은 CLI의 output_tokens 합계입니다.
모델명과 effort는 요청 설정입니다. 서버 내부 라우팅과 실제 과금액은 확인하지 않았습니다.

### 실패 사례

- [Fable 5.2 low의 첫 SMT-LIB 식](exp002/runs/claude-fable-5-2-low-smt/1.json)은 과제의 허용 목록에 없는 불리언 상수 `false`를 사용했습니다. 형식 위반으로 처리했습니다. 별도 확인에서 Z3는 이 식을 실행했고 6,912건 모두 정답이었습니다. 두 번째 답은 형식과 의미를 모두 충족했습니다.

- [Luna high의 첫 TLA+ 식](exp002/runs/gpt-6-luna-high-tla/1.json)은 마지막 조건에서 논리곱과 논리합을 괄호 없이 섞었습니다. 두 번째 식은 괄호를 추가했습니다.
- [Sol low의 첫 SMT-LIB 식](exp002/runs/gpt-6-sol-low-smt/1.json)은 닫는 괄호가 하나 부족했습니다.
  [두 번째 식](exp002/runs/gpt-6-sol-low-smt/2.json)은 실행됐지만 납부액과 환급액이 모두 0일 때도 세금 오류를 반환하는 등 42건을 틀렸습니다.
  첫 반례를 제공한 뒤 세 번째 식은 전부 통과했습니다.

### 실험 절차

1. [고정 프롬프트](exp002/prompt.txt)로 7개 우선순위 규칙과 기본값을 표현하는 정수식을 요청합니다. 언어명과 허용 연산자만 바꿉니다.
2. [채점기](exp002/verify.py)는 TLA+는 TLC로, SMT-LIB는 Z3로 평가합니다. 계좌 수 3가지 × 불리언 8개 × 납부액 3가지 × 환급액 3가지로 만든 6,912개 입력에서 Python 판정표와 모두 일치해야 통과합니다.
3. [Ralph 방식 반복 실행기](exp002/loop.py)는 매회 새 CLI 세션을 엽니다. 같은 지시문에 직전 파일에서 읽은 식과 검증 결과를 덧붙입니다. 실행 실패에는 일반 오류 메시지를, 오답에는 불일치 수와 첫 반례를 줍니다. 통과 또는 3회에서 중단합니다. Claude Code의 Stop 훅은 사용하지 않습니다.

[전체 기록](exp002/runs) 중 기존 Codex 파일럿은 첫 답 8개와 수정 답 3개입니다. 첫 답을 수집하는 동안 채점기를 작성했고 이후 실패 건을 재시도했습니다.
입력 중 4,608개는 첫 규칙인 중복 거절에 해당합니다. 이 실험은 유한한 입력에서 판정식의 의미를 검사합니다. 상태 전이, 일반 정리 증명, 전체 모듈 작성 능력은 측정하지 않습니다.

### 재현

Python 3.10 이상, uv, Java 21과 PATH의 tlc(TLC 2.19)를 사용했습니다. uv는 z3-solver 5.5.0을 준비합니다.
저장된 답을 다시 채점할 때는 모델을 호출하지 않습니다.

```sh
cd exp002
python3 -m unittest
python3 loop.py
```

새 실험은 인증된 Codex CLI(실험 버전 0.179.0)에서 `python3 loop.py new`로 실행합니다.
Claude Code는 `python3 loop.py new claude`, AGY는 `python3 loop.py new agy`로 실행합니다. Codex 최대 36회, Claude Code 최대 48회, AGY 최대 24회 모델 사용량이 발생합니다. fresh 폴더에 저장하며 중단 후 같은 명령으로 이어서 실행합니다.

저장한 runs 데이터에서 대시보드용 파일을 다시 만들려면 exp002에서 `python3 dashboard.py`를 실행합니다. GitHub Pages는 main의 docs 폴더를 게시합니다.

## EXP-001 · 검증 조건 비교

[선행 실험](EXP001.md)에서는 승인 조건만 검사할 때 놓치는 잘못된 거절과 판정 순서 오류를 확인했습니다.
