package com.yunmu.service;

import com.yunmu.dto.LoginRequest;
import com.yunmu.dto.LoginResponse;
import com.yunmu.entity.User;
import com.yunmu.repository.UserRepository;
import com.yunmu.util.JwtUtil;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

import org.springframework.security.crypto.password.PasswordEncoder;

import java.nio.charset.StandardCharsets;

@Service
@RequiredArgsConstructor
public class AuthService {

    private final UserRepository userRepository;
    private final JwtUtil jwtUtil;
    private final PasswordEncoder passwordEncoder;

    public LoginResponse login(LoginRequest req) {
        String username = req.getUsername() == null ? "" : req.getUsername().trim();
        String password = req.getPassword();
        if (username.isBlank() || username.length() > 64 || password == null || password.isBlank()
                || password.getBytes(StandardCharsets.UTF_8).length > 72) {
            return invalidLogin();
        }
        User user = userRepository.findByUsername(username).orElse(null);
        if (user == null || user.getPasswordHash() == null
                || !passwordEncoder.matches(password, user.getPasswordHash())) {
            return invalidLogin();
        }
        // 管理员可从牧场入口进入受限工作台，普通账号永远不能获得管理权限。
        String role = req.getPortal() == null ? user.getRole() : req.getPortal();
        boolean pasture = "USER".equals(role);
        boolean admin = "ADMIN".equals(user.getRole());
        boolean permitted = switch (user.getRole()) {
            case "ADMIN" -> pasture || "ADMIN".equals(role);
            case "USER" -> pasture;
            default -> false;
        };
        if (!permitted) {
            return invalidLogin();
        }
        String token = jwtUtil.generateToken(user.getUsername(), role);
        return LoginResponse.builder()
                .success(true)
                .token(token)
                .role(role)
                .username(user.getUsername())
                .displayName(admin && pasture ? "饲养员" : user.getDisplayName())
                .message("登录成功")
                .build();
    }

    private LoginResponse invalidLogin() {
        return LoginResponse.builder().success(false).message("账号或密码不正确").build();
    }
}
