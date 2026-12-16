package com.yunmu.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.yunmu.config.JwtAuthenticationFilter;
import com.yunmu.config.SecurityConfig;
import com.yunmu.entity.User;
import com.yunmu.repository.UserRepository;
import com.yunmu.service.AuthService;
import com.yunmu.util.JwtUtil;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.context.annotation.Import;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.test.web.servlet.MockMvc;

import java.util.Map;
import java.util.Optional;

import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@WebMvcTest(AuthController.class)
@Import({SecurityConfig.class, JwtAuthenticationFilter.class, AuthService.class, JwtUtil.class})
class AuthControllerTest {
    @Autowired MockMvc mvc;
    @Autowired PasswordEncoder encoder;
    @Autowired ObjectMapper mapper;
    @MockBean UserRepository users;

    @Test
    void loginRequiresCredentials() throws Exception {
        mvc.perform(get("/api/auth/me")).andExpect(status().isUnauthorized());
        mvc.perform(post("/api/auth/login").contentType("application/json")
                .content(mapper.writeValueAsBytes(Map.of("role", "ADMIN"))))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void errorDispatchPreservesBusinessStatus() throws Exception {
        mvc.perform(get("/error").with(request -> {
                    request.setDispatcherType(jakarta.servlet.DispatcherType.ERROR);
                    return request;
                })
                        .requestAttr(jakarta.servlet.RequestDispatcher.ERROR_STATUS_CODE, 404))
                .andExpect(status().isNotFound());
    }

    @Test
    void userSessionHasNoAccessToManagementHistory() throws Exception {
        User user = User.builder().username("keeper").role("USER")
                .passwordHash(encoder.encode("sample-only")).build();
        when(users.findByUsername("keeper")).thenReturn(Optional.of(user));
        var result = mvc.perform(post("/api/auth/login").contentType("application/json")
                .content(mapper.writeValueAsBytes(Map.of("username", "keeper", "password", "sample-only"))))
                .andExpect(status().isOk()).andExpect(jsonPath("$.role").value("USER")).andReturn();
        var token = mapper.readTree(result.getResponse().getContentAsByteArray()).get("token").asText();
        mvc.perform(get("/api/auth/me").header("Authorization", "Bearer " + token))
                .andExpect(status().isOk()).andExpect(jsonPath("$.username").value("keeper"));
        mvc.perform(get("/api/realtime/history/animal").header("Authorization", "Bearer " + token))
                .andExpect(status().isForbidden());
    }
}
