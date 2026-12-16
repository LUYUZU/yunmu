package com.yunmu.config;

import com.yunmu.entity.User;
import com.yunmu.repository.UserRepository;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;

import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;
import org.springframework.security.crypto.password.PasswordEncoder;

import java.nio.charset.StandardCharsets;

/** 仅在预置账号没有密码时初始化，保留已有密码及角色。 */
@Slf4j
@Component
@RequiredArgsConstructor
public class DataInitializer implements CommandLineRunner {

    private final UserRepository userRepository;
    private final PasswordEncoder passwordEncoder;
    private final Environment environment;

    @Override
    public void run(String... args) {
        if (environment.acceptsProfiles(Profiles.of("dev & !prod"))) {
            initialize("admin", "ADMIN", "系统管理员", "YUNMU_ADMIN_PASSWORD", "admin123");
            return;
        }
        initialize("admin", "ADMIN", "系统管理员", "YUNMU_ADMIN_PASSWORD", "");
        initialize("keeper", "USER", "饲养员", "YUNMU_KEEPER_PASSWORD", "");
    }

    private void initialize(String username, String role, String displayName, String key, String defaultPassword) {
        User user = userRepository.findByUsername(username).orElseGet(() -> User.builder()
                .username(username).role(role).displayName(displayName).build());
        if (user.getPasswordHash() != null && !user.getPasswordHash().isBlank()) return;

        String password = environment.getProperty(key, defaultPassword);
        if (password.isBlank() || password.length() < 8 || password.getBytes(StandardCharsets.UTF_8).length > 72) {
            log.warn("账号 {} 尚未启用。请配置 {} 并重启服务，初始密码至少 8 个字符，最多 72 字节", username, key);
            return;
        }
        user.setPasswordHash(passwordEncoder.encode(password));
        userRepository.save(user);
        log.info("预置账号 {} 已启用", username);
    }
}
