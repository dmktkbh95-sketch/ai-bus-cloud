# HARU Alpha 첫 한 턴 — 맥·폰 체크리스트

목표: 폰에서 앱 열기 → 서버 접속 → 로컬 모델이 일정 근거로 답하기. 이 한 턴이 첫 MVP다. 실행(승인 후 일정 변경)은 그다음.

정본: PR #8 `b8788faa` (v0.4.2). 저장소 `dmktkbh95-sketch/ai-bus-cloud`, 브랜치 `buddy/server-v0.1.9`, 앱 루트 `personal-agent/`.

## 0. 준비 (맥)

```bash
brew install ollama || true
ollama serve            # 11434, loopback만 열린다
ollama pull qwen3:4b    # 8GB 메모리 기준. 16GB면 gemma4:12b, 32GB면 gpt-oss:20b
curl -s localhost:11434/api/tags | head -c 300   # 모델 목록에 방금 받은 모델이 보여야 한다
```

## 1. 서버 기동

```bash
cd personal-agent
./serve.sh              # .haru-token을 만들고 재사용한다. 화면에 주소와 토큰이 찍힌다
curl -s localhost:8080/health    # 200
```

`serve.sh`가 워커도 함께 켠다. 토큰은 `.haru-token`에 있고 앱 접속 때 입력한다.

## 2. 폰에서 접속 (HTTPS)

- cleartext(LAN 평문 HTTP)는 쓰지 않는다. 앱 설정이 `cleartext: false`, `allowMixedContent: false`다.
- Tailscale로 맥에 붙인다: 맥과 폰에 같은 tailnet 로그인 → `tailscale ip -4`로 나온 100.x 주소를 앱에 넣는다.
- 앱에 넣을 값: 서버 주소 `https://<tailscale-호스트>` (또는 Tailscale Serve로 붙인 주소), 접속 토큰 `.haru-token` 값.
- Tailscale Serve를 쓰면 인증서가 자동으로 붙는다: `tailscale serve https / http://127.0.0.1:8080`.

## 3. 한 턴 확인 (이 순서로)

1. 앱에서 대화 화면이 열린다.
2. "내일 일정 뭐야"라고 보낸다.
3. 서버가 로그인 사용자의 일정만 읽어 근거로 넣는다. 응답 첫 조각이 전체 생성 전에 도착해야 한다(스트리밍).
4. 일정이 없거나 근거를 하나로 정할 수 없으면 "모른다"고 답해야 한다. 추측하면 실패다.
5. 완료 신호(`done`/`[DONE]`) 없이 끊기면 실패로 남고 부분 응답이 저장되지 않아야 한다.

통과 기준: 1~4가 한 번에 되면 첫 MVP. 5는 끊어서 확인한다(비행기 모드로 한 번).

## 4. 실행 1건 (Alpha)

1. "내일 3시 팀 싱크 잡아줘" → 승인 대기 카드가 뜬다.
2. 카드 내용을 확인하고 승인 → 워커가 실행한다.
3. 결과 화면에 실행 결과가 남고, 같은 승인으로 두 번 실행되지 않는다.
4. 승인 후 내용이 바뀌면 `payload_changed`로 막힌다.

## 걸리면 볼 곳

| 증상 | 먼저 볼 것 |
| --- | --- |
| 모델 연결 안 됨 | `ollama serve`가 떠 있는지, 모델 이름이 앱 설정과 같은지 |
| 모델 없음 | `ollama list`에 없으면 `pull` |
| 폰에서 접속 안 됨 | tailnet 로그인, `tailscale ip -4` 주소, 방화벽 |
| 401/403 | `.haru-token` 값이 앱과 같은지 |
| 응답이 한 번에 다 옴 | 스트리밍 경로 확인 — 완료 신호 처리 |
| 승인 버튼이 비활성 | 앱이 `actionHash`를 못 받은 경우. 서버 응답의 작업 객체 확인 |

## 이 체크리스트로 확인되지 않는 것

- 실제 모델의 답변 품질·속도(TTFT, tokens/sec)는 이 문서로 측정되지 않는다. 앱 화면에서 직접 본다.
- 유료 API 비용은 여기서 발생하지 않는다(로컬 추론).
