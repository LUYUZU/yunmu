package com.yunmu.dto;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;

@Data
@Builder
@AllArgsConstructor
public class LoginResponse {
    private boolean success;
    private String token;
    private String role;
    private String username;
    private String displayName;
    private String message;
}