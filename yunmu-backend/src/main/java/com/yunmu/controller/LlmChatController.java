// LlmChatController.java
// AI 助手对话接口：前端 → Java → Python llm_gateway.py（DeepSeek/OpenAI 兼容）
// 未配置 API Key 时 Python 网关返回 503，本接口透传并附带明确降级提示
package com.yunmu.controller;

import com.alibaba.fastjson2.JSON;
import com.alibaba.fastjson2.JSONObject;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.HttpStatusCodeException;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestTemplate;

import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Slf4j
@RestController
@RequestMapping("/api/llm")
// 缺陷 G 修复：本项目其余 9 个 Controller 均已标注 @CrossOrigin(origins = "*")，
// 唯独 AI 助手的 LlmChatController 遗漏，导致前端（:3000）直连后端（:8080）时
// 被浏览器 CORS 策略拦截，表现为「明明配置了 API Key，前端却提示未检测到」。
@CrossOrigin(origins = "*")
public class LlmChatController {

    /** 通用 RestTemplate（读超时 30s），用于 /capabilities 这类快接口。 */
    @Autowired
    private RestTemplate restTemplate;

    /**
     * LLM 会话专用的长超时 RestTemplate（默认读超时 180s）。
     * Python 侧单次上游调用超时 60s 且对瞬时故障最多重试 3 次，
     * 若沿用 30s 的通用客户端，会在 Python 还没重试完就先超时。
     */
    @Autowired
    @Qualifier("llmRestTemplate")
    private RestTemplate llmRestTemplate;

    @Value("${yunmu.python-service.url:http://localhost:5000}")
    private String pythonServiceUrl;

    @Value("${yunmu.python-service.timeout:30000}")
    private int pythonServiceTimeout;

    /**
     * 与 Python 端 YUNMU_API_TOKEN 一致。
     * Python 的 /api/llm/chat 等接口受 _require_auth 保护，Java 转发时必须带上
     * X-API-Token 头，否则会被 Python 以 401 拒绝（AI 助手直接不可用）。
     */
    @Value("${yunmu.python-service.auth-token:}")
    private String pythonAuthToken;

    /** 构造带鉴权头的请求头。 */
    private HttpHeaders buildAuthHeaders() {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.setAccept(Collections.singletonList(MediaType.APPLICATION_JSON));
        if (pythonAuthToken != null && !pythonAuthToken.isEmpty()) {
            headers.set("X-API-Token", pythonAuthToken);
        }
        return headers;
    }

    /**
     * AI 助手多轮对话：透传消息历史到 Python LLM 网关（llm_gateway.py 的 /api/llm/chat）。
     * 请求体：{"history": [{"role":"user"/"assistant","content":"..."}], "message": "..."}
     */
    @PostMapping("/chat")
    public ResponseEntity<?> chat(@RequestBody Map<String, Object> requestBody) {
        try {
            Object messageObj = requestBody.get("message");
            if (messageObj == null || messageObj.toString().trim().isEmpty()) {
                return ResponseEntity.badRequest().body(Map.of(
                        "success", false,
                        "error", "message 不能为空"
                ));
            }

            String url = pythonServiceUrl + "/api/llm/chat";
            HttpHeaders headers = buildAuthHeaders();

            Map<String, Object> payload = new HashMap<>();
            payload.put("message", messageObj.toString());
            Object historyObj = requestBody.get("history");
            if (historyObj instanceof List) {
                payload.put("history", historyObj);
            }

            HttpEntity<Map<String, Object>> entity = new HttpEntity<>(payload, headers);

            ResponseEntity<String> response = llmRestTemplate.exchange(
                    url,
                    HttpMethod.POST,
                    entity,
                    String.class
            );

            int status = response.getStatusCode().value();
            if (status == HttpStatus.OK.value()) {
                JSONObject json = JSON.parseObject(response.getBody());
                if (Boolean.TRUE.equals(json.getBoolean("success"))) {
                    return ResponseEntity.ok(json);
                }
                return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR)
                        .body(json);
            }

            if (status == HttpStatus.SERVICE_UNAVAILABLE.value()) {
                // Python 网关明确返回 503：未配置 LLM API Key，透传降级提示
                return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE)
                        .body(Map.of(
                                "success", false,
                                "error", "LLM 服务未配置 API Key，请先配置 DEEPSEEK_API_KEY / OPENAI_API_KEY",
                                "code", "LLM_NOT_CONFIGURED"
                        ));
            }

            log.error("调用 Python LLM 网关失败，状态码：{}", status);
            return ResponseEntity.status(HttpStatus.BAD_GATEWAY)
                    .body(Map.of("success", false, "error", "LLM 网关调用失败，状态码: " + status));

        } catch (HttpStatusCodeException e) {
            // 关键修复：RestTemplate 使用默认的 DefaultResponseErrorHandler，任何 4xx/5xx
            // 都会直接抛 HttpStatusCodeException，上面「按状态码判断」的分支根本不会执行——
            // 也就是说 503「未配置 API Key」的友好提示此前是死代码，所有上游错误都被
            // 统一压成 502 + 一句「LLM 网关调用失败」，真正原因（Key 失效 / 额度不足 /
            // 上游超时）在链路中被彻底丢弃。
            // 这里显式接住异常，把 Python 返回的状态码与错误体原样透传给前端。
            int status = e.getStatusCode().value();
            String rawBody = e.getResponseBodyAsString();

            String error = null;
            String reason = null;
            String detail = null;
            String code = null;
            try {
                JSONObject json = JSON.parseObject(rawBody);
                if (json != null) {
                    error = json.getString("error");
                    reason = json.getString("reason");
                    detail = json.getString("detail");
                    code = json.getString("code");
                }
            } catch (Exception ignore) {
                // 上游返回的不是 JSON，保留原始片段作为细节
            }
            if (error == null || error.isBlank()) {
                error = "LLM 网关返回 HTTP " + status
                        + (rawBody != null && !rawBody.isBlank() ? "：" + truncate(rawBody, 200) : "");
            }
            log.warn("Python LLM 网关返回 {}（reason={}）：{}", status, reason, truncate(error, 300));

            Map<String, Object> body = new HashMap<>();
            body.put("success", false);
            body.put("error", error);
            body.put("reason", reason == null ? "unknown" : reason);
            body.put("detail", detail == null ? "" : detail);
            body.put("code", code == null ? "LLM_UPSTREAM_ERROR" : code);
            // 透传上游状态码，让前端能区分「未配置(503)」「限流(429)」「上游故障(502)」「超时(504)」
            return ResponseEntity.status(status).body(body);

        } catch (ResourceAccessException e) {
            // 连接被拒 / 读超时 / 连接中断，都归到这一类。区分「真超时」与「连不上」，
            // 两者的处置动作完全不同（前者重试，后者查服务是否启动、端口是否正确）。
            Throwable cause = e.getCause();
            String msg = String.valueOf(e.getMessage());
            boolean isTimeout = cause instanceof java.net.SocketTimeoutException
                    || msg.toLowerCase().contains("timed out");
            log.error("AI 助手对话{}：{}", isTimeout ? "超时" : "无法连接 Python LLM 网关", msg);
            if (isTimeout) {
                return ResponseEntity.status(HttpStatus.GATEWAY_TIMEOUT)
                        .body(Map.of(
                                "success", false,
                                "error", "LLM 上游响应超时，请稍后重试",
                                "reason", "timeout",
                                "detail", msg,
                                "code", "LLM_TIMEOUT"
                        ));
            }
            return ResponseEntity.status(HttpStatus.BAD_GATEWAY)
                    .body(Map.of(
                            "success", false,
                            "error", "无法连接 Python LLM 服务（" + pythonServiceUrl + "），请确认 Python 服务已启动",
                            "reason", "network",
                            "detail", msg,
                            "code", "LLM_UPSTREAM_ERROR"
                    ));
        } catch (Exception e) {
            log.error("AI 助手对话失败", e);
            return ResponseEntity.status(HttpStatus.BAD_GATEWAY)
                    .body(Map.of(
                            "success", false,
                            "error", "LLM 网关不可用: " + e.getMessage(),
                            "reason", "network",
                            "code", "LLM_UPSTREAM_ERROR"
                    ));
        }
    }

    /** 截断过长文本，避免把上游整段响应体塞进日志或响应。 */
    private static String truncate(String s, int max) {
        if (s == null) {
            return "";
        }
        return s.length() <= max ? s : s.substring(0, max) + "…";
    }

    /**
     * 查询 LLM 网关能力（是否可用、支持哪些能力），供前端初始化 AI 助手时探测。
     * 转发到 Python 网关的 /api/llm/status，解析 capabilities.available。
     */
    @GetMapping("/capabilities")
    public ResponseEntity<?> capabilities() {
        try {
            String url = pythonServiceUrl + "/api/llm/status";
            // /api/llm/status 在 Python 侧当前未加鉴权，但仍带上 token 以兼容后续收紧
            ResponseEntity<String> response = restTemplate.exchange(
                    url,
                    HttpMethod.GET,
                    new HttpEntity<>(buildAuthHeaders()),
                    String.class
            );
            if (response.getStatusCode() == HttpStatus.OK && response.getBody() != null) {
                JSONObject json = JSON.parseObject(response.getBody());
                JSONObject caps = json.getJSONObject("capabilities");
                boolean available = caps != null && Boolean.TRUE.equals(caps.getBoolean("available"));
                return ResponseEntity.ok(Map.of(
                        "success", true,
                        "available", available,
                        "capabilities", caps != null ? caps : new JSONObject()
                ));
            }
            return ResponseEntity.status(HttpStatus.BAD_GATEWAY)
                    .body(Map.of("success", false, "error", "LLM 网关能力查询失败"));
        } catch (Exception e) {
            log.error("查询 LLM 网关能力失败", e);
            return ResponseEntity.status(HttpStatus.BAD_GATEWAY)
                    .body(Map.of("success", false, "error", "LLM 网关不可用: " + e.getMessage()));
        }
    }
}
