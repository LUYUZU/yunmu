package com.yunmu.util;

import io.jsonwebtoken.Claims;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import javax.crypto.SecretKey;
import java.nio.charset.StandardCharsets;
import java.util.Date;

/**
 * JWT 生成与解析工具。
 *
 * 账号密码登录后签发含 username/role 的 token；前端在 Authorization 头携带 Bearer token，
 * JwtAuthenticationFilter 解析后填充 SecurityContext 以驱动 @PreAuthorize 鉴权。
 */
@Slf4j
@Component
public class JwtUtil {

    @Value("${yunmu.jwt.secret}")
    private String secret;

    @Value("${yunmu.jwt.expire-ms:43200000}")
    private long expireMs;

    private SecretKey key() {
        return Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8));
    }

    public String generateToken(String username, String role) {
        Date now = new Date();
        return Jwts.builder()
                .subject(username)
                .claim("amr", "pwd")
                .claim("role", role)
                .issuedAt(now)
                .expiration(new Date(now.getTime() + expireMs))
                .signWith(key())
                .compact();
    }

    /** 解析 token，失败返回 null（由调用方按未认证处理） */
    public Claims parse(String token) {
        try {
            return Jwts.parser()
                    .require("amr", "pwd")
                    .verifyWith(key())
                    .build()
                    .parseSignedClaims(token)
                    .getPayload();
        } catch (Exception e) {
            log.debug("JWT 解析失败: {}", e.getMessage());
            return null;
        }
    }

    public String getUsername(Claims c) { return c.getSubject(); }

    public String getRole(Claims c) { return String.valueOf(c.get("role")); }
}