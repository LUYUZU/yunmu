package com.yunmu.dto;

import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class LoginRequest {
    /** 入口只用于选择同等或更低的权限。 */
    private String portal;
    private String username;
    private String password;
}
