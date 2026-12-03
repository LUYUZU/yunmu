package com.yunmu.config;

import com.yunmu.util.JwtUtil;
import io.jsonwebtoken.Claims;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.server.ServerHttpRequest;
import org.springframework.http.server.ServerHttpResponse;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.WebSocketHandler;
import org.springframework.web.socket.server.HandshakeInterceptor;
import org.springframework.web.util.UriComponentsBuilder;

import java.util.Map;

/**
 * WebSocket 握手鉴权拦截器。
 *
 * 鉴权顺序：
 * 1) 未配置静态 token 且未携带 token 参数 → 放行（本地演示默认）
 * 2) 携带 token 参数且能解析为有效 JWT → 放行（登录后前端携带 Bearer token 连接）
 * 3) 携带 token 参数且等于配置的静态 auth-token → 放行（兼容旧客户端）
 * 4) 其余 → 拒绝握手
 */
@Slf4j
@Component
public class WebSocketAuthInterceptor implements HandshakeInterceptor {

    @Value("${yunmu.websocket.auth-token:}")
    private String authToken;

    @Autowired
    private JwtUtil jwtUtil;

    @Override
    public boolean beforeHandshake(ServerHttpRequest request, ServerHttpResponse response,
                                    WebSocketHandler wsHandler, Map<String, Object> attributes) {
        String provided = UriComponentsBuilder.fromUri(request.getURI())
                .build().getQueryParams().getFirst("token");
        if (provided == null) {
            provided = request.getHeaders().getFirst("X-WS-Token");
        }

        // 未携带任何 token：仅当未配置静态 token 时放行（演示模式）
        if (provided == null || provided.isBlank()) {
            if (authToken == null || authToken.isBlank()) return true;
            log.warn("WebSocket 握手鉴权失败: 缺少 token");
            return false;
        }

        // 携带 token：优先按 JWT 解析
        Claims claims = jwtUtil.parse(provided);
        if (claims != null) return true;

        // 回退到静态 token 校验
        if (authToken != null && !authToken.isBlank() && authToken.equals(provided)) return true;

        log.warn("WebSocket 握手鉴权失败: token 无效");
        return false;
    }

    @Override
    public void afterHandshake(ServerHttpRequest request, ServerHttpResponse response,
                               WebSocketHandler wsHandler, Exception exception) {
        // no-op
    }
}
