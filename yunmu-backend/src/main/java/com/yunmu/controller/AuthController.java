package com.yunmu.controller;

import com.yunmu.dto.LoginRequest;
import com.yunmu.dto.LoginResponse;
import com.yunmu.service.AuthService;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.*;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;

@RestController
@RequestMapping("/api/auth")
@RequiredArgsConstructor
public class AuthController {

    private final AuthService authService;

    @PostMapping("/login")
    public ResponseEntity<LoginResponse> login(@RequestBody LoginRequest request) {
        LoginResponse result = authService.login(request);
        return ResponseEntity.status(result.isSuccess() ? 200 : 401).body(result);
    }

    @GetMapping("/me")
    public LoginResponse me(Authentication auth) {
        String role = auth.getAuthorities().iterator().next().getAuthority().substring("ROLE_".length());
        return LoginResponse.builder().success(true).username(auth.getName()).role(role).build();
    }
}
