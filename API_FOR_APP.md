# 앱 ↔ AI 서버 연동 명세

AI 서버(Python/FastAPI)는 GPU가 달린 PC에서 돌아갑니다. **휴대폰과 PC가 같은 와이파이**에 있어야 합니다.

```
Base URL : http://172.20.10.10:8000
API 문서 : http://172.20.10.10:8000/docs   ← 브라우저에서 직접 테스트 가능
헬스체크 : http://172.20.10.10:8000/        → {"status":"ok", ...}
```

기존 Node 서버(`http://172.20.10.10:3000`, Claude 핏 분석)는 그대로 두고, **아바타/피팅만 8000 포트**로 호출하면 됩니다.

> IP는 와이파이 환경이 바뀌면 달라집니다. 서버 실행 시 콘솔에 찍히는 주소를 쓰세요.
> 앱에서는 `const String kAiBaseUrl = 'http://172.20.10.10:8000';` 처럼 한 곳에 상수로 빼 두는 것을 권합니다.

---

## 0. 먼저 해야 할 설정 (평문 HTTP 허용)

서버가 `https`가 아니라 `http`라서, 설정 없이는 iOS/Android 모두 요청이 차단됩니다.

**Android** — `android/app/src/main/AndroidManifest.xml`

```xml
<application
    android:usesCleartextTraffic="true"
    ... >
```

**iOS** — `ios/Runner/Info.plist`

```xml
<key>NSAppTransportSecurity</key>
<dict>
    <key>NSAllowsArbitraryLoads</key>
    <true/>
</dict>
```

3D 뷰어(`model_viewer_plus`)는 내부적으로 WebView를 쓰므로 이 설정이 없으면 **모델이 안 보이고 화면만 하얗게** 나옵니다.

---

## 전체 흐름

**두 작업 모두 오래 걸리므로 POST는 즉시 응답하고 GET으로 폴링합니다.** 아바타 생성 약 30초, 피팅 수 분. 요청을 붙잡고 기다리면 휴대폰 네트워크가 연결을 끊어 `Failed to fetch` 가 납니다(실제로 겪은 문제입니다).

```
[1] 신체 정보 입력  ──POST /api/v1/avatar──▶  session_id  (즉시 응답)
                                               │
[2] 2초마다 GET /api/v1/avatar/{session_id} ───┘
        status == "ready"  →  model_url (GLB)

[3] 3D 아바타 360도 회전 뷰 (model_viewer)

[4] "3D 가상 피팅" 버튼
        옷 정면/후면 사진  ──POST /api/v1/tryon──▶  job_id  (즉시 응답)
                                                      │
[5] 3초마다 GET /api/v1/tryon/{job_id}  ──────────────┘
        status == "done"  →  front_image_url / back_image_url

[6] 두 장을 화면에 표시
```

`session_id`는 [1]에서 받아 **앱에 저장해 두고 [4]에서 다시 보냅니다.** 신체 정보가 바뀌지 않는 한 계속 재사용하면 됩니다(아바타를 다시 만들 필요 없음).

---

## [1] 아바타 생성 시작 — `POST /api/v1/avatar`

Content-Type: `application/json`

```json
{
  "height_cm": 178,
  "weight_kg": 76,
  "gender": "FEMALE",
  "top_size": "M",
  "bottom_size": 28,
  "body_type": "보통",
  "arm_down": 1.1
}
```

| 필드 | 타입 | 값 | 비고 |
|---|---|---|---|
| `height_cm` | number | 키(cm) | |
| `weight_kg` | number | 몸무게(kg) | |
| `gender` | string | `MALE` / `FEMALE` / `NEUTRAL` | |
| `top_size` | string | `S` `M` `L` `XL` `XXL` | |
| `bottom_size` | number | 하의 인치 (예: 28) | |
| `body_type` | string | `마른 체형` / `보통` / `통통한 체형` | |
| `arm_down` | number | 기본 1.1 | **바꾸지 마세요.** 팔 각도(라디안). 피팅 품질에 직결됩니다 |

전부 생략 가능하며 생략 시 기본값이 들어갑니다.

**응답 202** (즉시 반환)

```json
{
  "session_id": "a3f9c2b81d04",
  "status": "building",
  "status_url": "http://172.20.10.10:8000/api/v1/avatar/a3f9c2b81d04",
  "poll_interval_sec": 2,
  "estimated_sec": 30
}
```

이 시점에는 아직 아바타가 없습니다. `session_id`를 저장하고 [2]로 넘어가세요.

---

## [2] 아바타 완성 대기 — `GET /api/v1/avatar/{session_id}`

**2초 간격**으로 호출합니다.

생성 중:

```json
{ "session_id": "a3f9c2b81d04", "status": "building", "error": null,
  "model_url": null, "front_image_url": null, "back_image_url": null }
```

완성(보통 30초 뒤):

```json
{
  "session_id": "a3f9c2b81d04",
  "status": "ready",
  "model_url": "http://172.20.10.10:8000/static/a3f9c2b81d04/avatar.glb",
  "model_format": "glb",
  "obj_url": "http://172.20.10.10:8000/static/a3f9c2b81d04/avatar.obj",
  "front_image_url": "http://172.20.10.10:8000/static/a3f9c2b81d04/avatar_front.png",
  "back_image_url":  "http://172.20.10.10:8000/static/a3f9c2b81d04/avatar_back.png"
}
```

| `status` | 의미 |
|---|---|
| `building` | 생성 중. 계속 폴링 |
| `ready` | 완료. `model_url` 사용 |
| `error` | 실패. `error` 필드에 사유 |

- `model_url` : **360도 회전 뷰에 쓸 3D 모델(GLB)**. 약 280KB.
- `front_image_url` / `back_image_url` : 아바타를 정면·후면에서 찍은 2D 렌더(768×1024). 피팅 전 미리보기용.

한 번 `ready`가 된 세션은 서버에 계속 남아 있으므로, 같은 `session_id`로 언제든 다시 조회할 수 있습니다.

---

## [3] 3D 아바타 360도 회전

GLB는 표준 glTF 포맷이라 어떤 3D 뷰어에서도 열립니다. Flutter는 `model_viewer_plus`가 가장 간단합니다.

`pubspec.yaml`

```yaml
dependencies:
  model_viewer_plus: ^1.7.2
  http: ^1.2.0
```

```dart
import 'package:model_viewer_plus/model_viewer_plus.dart';

ModelViewer(
  src: modelUrl,              // [1]에서 받은 model_url 그대로
  alt: '내 3D 아바타',
  autoRotate: true,           // 자동 360도 회전
  cameraControls: true,       // 손가락으로 드래그해서 돌리기
  disableZoom: false,
  backgroundColor: const Color(0xFFF5F5F5),
  ar: false,
)
```

참고 사항:
- 모델은 **Y-up, 정면이 +Z**(glTF 표준)이고 발바닥이 원점 높이에 오도록 맞춰져 있어, 뷰어를 열면 정면을 보고 서 있는 상태로 나옵니다. 별도 회전 보정이 필요 없습니다.
- 단위는 미터입니다(키 1.78 = 178cm). 뷰어가 알아서 프레이밍합니다.
- 텍스처 없이 피부색 정점 컬러만 들어 있어 **얼굴·옷은 없는 맨몸 마네킹** 형태입니다. 이게 정상이며, 옷 입은 모습은 [4]의 2D 피팅 이미지로 보여줍니다.
- `model_viewer_plus`가 문제되면 `flutter_3d_controller` 패키지도 GLB를 지원합니다.

---

## [4] 가상 피팅 시작 — `POST /api/v1/tryon`

Content-Type: `multipart/form-data`

| 필드 | 종류 | 필수 | 설명 |
|---|---|---|---|
| `session_id` | 텍스트 | ✅ | [1]에서 받은 값. **[2]에서 `ready`가 된 뒤** 호출해야 합니다(아직 생성 중이면 409) |
| `top_front` | 파일 | △ | 상의 **정면** 사진 |
| `top_back` | 파일 | | 상의 **후면** 사진. 없으면 정면 사진을 후면에도 사용 |
| `bottom_front` | 파일 | △ | 하의 **정면** 사진 |
| `bottom_back` | 파일 | | 하의 **후면** 사진. 없으면 정면 사진을 후면에도 사용 |
| `views` | 텍스트 | | 기본 `front,back`. 정면만 원하면 `front` (시간 절반) |
| `candidates` | 텍스트(정수) | | 기본 `2`. 후보를 여러 장 뽑아 가장 좋은 것을 고름. `1`이면 가장 빠르고, `3`이면 가장 안정적 |
| `steps` | 텍스트(정수) | | 기본 `20`. 디퓨전 스텝 수 |
| `seed` | 텍스트(정수) | | 기본 `7` |

△ = `top_front`와 `bottom_front` 중 **최소 하나**는 필요합니다. 상의만 입히거나 하의만 입히는 것도 됩니다.

**옷 사진 가이드** (결과 품질에 가장 큰 영향)
- 옷을 **바닥에 펼쳐 놓고 위에서** 찍거나, 배경이 단색인 쇼핑몰 상품컷이 가장 좋습니다.
- 사람이 입고 있는 사진, 옷걸이에 걸린 사진은 품질이 떨어집니다.
- 배경과 옷 색이 비슷하면 자동 크롭이 실패할 수 있습니다. 흰 배경에 어두운 옷 / 어두운 배경에 밝은 옷이 안전합니다.
- 서버가 자동으로 옷 영역을 잘라 768×1024로 맞추므로 앱에서 리사이즈할 필요는 없습니다. 다만 업로드 용량을 줄이려면 **긴 변 1500px 이하**로 줄여서 보내면 좋습니다.

**응답 202** (즉시 반환)

```json
{
  "job_id": "7c1e0ab93f52",
  "status": "pending",
  "status_url": "http://172.20.10.10:8000/api/v1/tryon/7c1e0ab93f52",
  "views": ["front", "back"],
  "poll_interval_sec": 3
}
```

---

## [5] 피팅 결과 폴링 — `GET /api/v1/tryon/{job_id}`

**3초 간격**으로 호출하세요.

```json
{
  "job_id": "7c1e0ab93f52",
  "session_id": "a3f9c2b81d04",
  "status": "running",
  "message": "정면 상의 합성 중",
  "progress": 0.25,
  "error": null,
  "front_image_url": null,
  "back_image_url": null
}
```

`status` 값:

| 값 | 의미 | 앱 동작 |
|---|---|---|
| `pending` | 대기 중 | 로딩 표시 |
| `running` | 처리 중 | `message`를 그대로 보여주면 됩니다("정면 하의 합성 중" 등). `progress`는 0.0~1.0 |
| `done` | 완료 | `front_image_url` / `back_image_url` 표시 |
| `error` | 실패 | `error` 필드에 사유 |

완료 시:

```json
{
  "status": "done",
  "message": "완료",
  "progress": 1.0,
  "front_image_url": "http://172.20.10.10:8000/static/a3f9c2b81d04/results/7c1e0ab93f52/final_front.png",
  "back_image_url":  "http://172.20.10.10:8000/static/a3f9c2b81d04/results/7c1e0ab93f52/final_back.png"
}
```

결과는 768×1024 PNG입니다. `Image.network(url)`로 바로 띄우면 됩니다. 서버에 파일로 남아 있어 다시 열어도 유효합니다.

**소요 시간** — GPU에서 실제로 확산 모델을 돌리므로 **수 분 걸립니다.** 정면+후면 × 상의+하의 = 4번의 합성이 순차로 돕니다. `views=front`, `candidates=1`로 하면 크게 줄어듭니다. 정확한 시간은 실측 후 공유하겠습니다.

→ 앱에서는 **HTTP 타임아웃을 늘리지 말고**, 폴링 방식(짧은 요청 반복)을 그대로 쓰세요. 피팅 화면에는 진행 메시지와 함께 "1~3분 정도 걸립니다" 안내를 넣어 주시면 좋습니다.

---

## [6] 참고: Claude 핏 분석 (기존 Node 서버, 포트 3000)

이미 붙어 있는 `POST http://172.20.10.10:3000/api/analyze-fit`은 그대로 씁니다. 피팅 결과 화면에서 텍스트 코멘트를 같이 보여주면 자연스럽습니다.

---

## Flutter 예제 코드

```dart
import 'dart:convert';
import 'dart:io';
import 'package:http/http.dart' as http;

const String kAiBaseUrl = 'http://172.20.10.10:8000';

class VtonApi {
  /// [1] 아바타 생성 시작 -> session_id 즉시 반환
  static Future<String> startAvatar({
    required double heightCm,
    required double weightKg,
    required String gender,      // 'MALE' | 'FEMALE'
    required String topSize,     // 'S' | 'M' | 'L' | 'XL'
    required double bottomSize,  // 인치
    String bodyType = '보통',
  }) async {
    final res = await http.post(
      Uri.parse('$kAiBaseUrl/api/v1/avatar'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'height_cm': heightCm,
        'weight_kg': weightKg,
        'gender': gender,
        'top_size': topSize,
        'bottom_size': bottomSize,
        'body_type': bodyType,
      }),
    ).timeout(const Duration(seconds: 15));   // 즉시 응답하므로 짧게

    if (res.statusCode != 202) {
      throw Exception('아바타 요청 실패: ${utf8.decode(res.bodyBytes)}');
    }
    return jsonDecode(utf8.decode(res.bodyBytes))['session_id'] as String;
  }

  /// [2] 아바타가 완성될 때까지 2초 간격 폴링
  static Future<Map<String, dynamic>> waitForAvatar(
    String sessionId, {
    Duration timeout = const Duration(minutes: 3),
  }) async {
    final deadline = DateTime.now().add(timeout);

    while (DateTime.now().isBefore(deadline)) {
      final res = await http
          .get(Uri.parse('$kAiBaseUrl/api/v1/avatar/$sessionId'))
          .timeout(const Duration(seconds: 15));
      final body = jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;

      if (body['status'] == 'ready') return body;   // model_url 포함
      if (body['status'] == 'error') {
        throw Exception('아바타 생성 실패: ${body['error']}');
      }
      await Future.delayed(const Duration(seconds: 2));
    }
    throw Exception('아바타 생성 시간이 초과되었습니다.');
  }

  /// [4] 옷 사진 업로드 -> 피팅 작업 시작
  static Future<String> startTryOn({
    required String sessionId,
    File? topFront,
    File? topBack,
    File? bottomFront,
    File? bottomBack,
    String views = 'front,back',
    int candidates = 2,
  }) async {
    final req = http.MultipartRequest(
      'POST', Uri.parse('$kAiBaseUrl/api/v1/tryon'),
    );
    req.fields['session_id'] = sessionId;
    req.fields['views'] = views;
    req.fields['candidates'] = '$candidates';

    Future<void> add(String field, File? f) async {
      if (f == null) return;
      req.files.add(await http.MultipartFile.fromPath(field, f.path));
    }

    await add('top_front', topFront);
    await add('top_back', topBack);
    await add('bottom_front', bottomFront);
    await add('bottom_back', bottomBack);

    final res = await http.Response.fromStream(await req.send());
    if (res.statusCode != 202) {
      throw Exception('피팅 요청 실패: ${utf8.decode(res.bodyBytes)}');
    }
    return jsonDecode(utf8.decode(res.bodyBytes))['job_id'] as String;
  }

  /// [5] 완료될 때까지 3초 간격 폴링
  static Future<Map<String, dynamic>> waitForResult(
    String jobId, {
    void Function(String message, double progress)? onProgress,
    Duration timeout = const Duration(minutes: 10),
  }) async {
    final deadline = DateTime.now().add(timeout);

    while (DateTime.now().isBefore(deadline)) {
      final res = await http
          .get(Uri.parse('$kAiBaseUrl/api/v1/tryon/$jobId'))
          .timeout(const Duration(seconds: 15));
      final body = jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;

      switch (body['status']) {
        case 'done':
          return body;   // front_image_url / back_image_url
        case 'error':
          throw Exception('피팅 실패: ${body['error']}');
        default:
          onProgress?.call(
            body['message'] ?? '처리 중',
            (body['progress'] as num?)?.toDouble() ?? 0.0,
          );
      }
      await Future.delayed(const Duration(seconds: 3));
    }
    throw Exception('시간이 초과되었습니다.');
  }
}
```

**화면에서 쓰는 예**

```dart
// 신체 정보 입력 완료 시 (약 30초 걸리므로 로딩 화면을 띄워 주세요)
final sessionId = await VtonApi.startAvatar(
  heightCm: 178, weightKg: 76, gender: 'FEMALE', topSize: 'M', bottomSize: 28,
);
final avatar = await VtonApi.waitForAvatar(sessionId);
setState(() {
  _sessionId = sessionId;
  _modelUrl  = avatar['model_url'];   // ModelViewer(src: _modelUrl)
});

// "3D 가상 피팅" 버튼
final jobId = await VtonApi.startTryOn(
  sessionId: _sessionId!,
  topFront: _topFrontFile,
  topBack: _topBackFile,
  bottomFront: _bottomFrontFile,
  bottomBack: _bottomBackFile,
);

final result = await VtonApi.waitForResult(
  jobId,
  onProgress: (msg, p) => setState(() { _msg = msg; _progress = p; }),
);

setState(() {
  _frontResultUrl = result['front_image_url'];
  _backResultUrl  = result['back_image_url'];
});
// Image.network(_frontResultUrl!) / Image.network(_backResultUrl!)
```

---

## 연결이 안 될 때 확인 순서

1. 휴대폰 브라우저에서 `http://172.20.10.10:8000/` 접속 → `{"status":"ok"}` 가 보이는지
2. 안 보이면 → 휴대폰과 PC가 같은 와이파이인지, PC 방화벽에서 8000 포트가 열려 있는지 (서버 담당자 확인)
3. 브라우저는 되는데 앱만 안 되면 → 위 **[0] 평문 HTTP 허용** 설정 누락
4. 3D 모델만 안 보이면 → GLB URL을 브라우저에 붙여 넣어 파일이 내려오는지 확인. 내려오면 WebView 쪽 cleartext 설정 문제
5. 피팅이 `error`로 끝나면 → `error` 필드 내용을 서버 담당자에게 전달
