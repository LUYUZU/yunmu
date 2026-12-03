package com.yunmu.config;

import lombok.extern.slf4j.Slf4j;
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
 * 默认令牌为空时放行全部连接（便于本地演示）；
 * 配置 yunmu.websocket.auth-token 后，客户端需在连接 URL 上携带 ?token=xxx
 * 或通过 X-WS-Token 头传递，否则拒绝握手，避免任意客户端订阅实时数据。
 */
@Slf4j
@Component
public class WebSocketAuthInterceptor implements HandshakeInterceptor {

    @Value("${yunmu.websocket.auth-token:}")
    private String authToken;

    @Override
    public boolean beforeHandshake(ServerHttpRequest request, ServerHttpResponse response,
                                   WebSocketHandler wsHandler, Map<String, Object> attributes) {
        if (authToken == null || authToken.isBlank()) {
            return true; // 未配置令牌：关闭鉴权
        }

        String provided = UriComponentsBuilder.fromUri(request.getURI())
                .build().getQueryParams().getFirst("token");
        if (provided == null) {
            provided = request.getHeaders().getFirst("X-WS-Token");
        }

        if (authToken.equals(provided)) {
            return true;
        }

        log.warn("WebSocket 握手鉴权失败: 缺少或错误的 token");
        return false;
    }

    @Override
    public void afterHandshake(ServerHttpRequest request, ServerHttpResponse response,
                               WebSocketHandler wsHandler, Exception exception) {
        // no-op
    }
}
