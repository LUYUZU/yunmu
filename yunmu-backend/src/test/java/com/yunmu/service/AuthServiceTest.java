package com.yunmu.service;

import com.yunmu.config.DataInitializer;
import com.yunmu.dto.LoginRequest;
import com.yunmu.entity.User;
import com.yunmu.repository.UserRepository;
import com.yunmu.util.JwtUtil;
import org.junit.jupiter.api.Test;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.test.util.ReflectionTestUtils;

import java.util.Optional;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class AuthServiceTest {
    private final UserRepository users = mock(UserRepository.class);
    private final BCryptPasswordEncoder encoder = new BCryptPasswordEncoder(4);
    private final JwtUtil jwt = new JwtUtil();
    private final AuthService auth = new AuthService(users, jwt, encoder);

    @Test
    void initializesOnlyMissingPasswordsAndSignsStoredRole() {
        ReflectionTestUtils.setField(jwt, "secret", "x".repeat(64));
        ReflectionTestUtils.setField(jwt, "expireMs", 60000L);
        User admin = User.builder().username("admin").role("ADMIN").passwordHash(encoder.encode("existing")).build();
        User keeper = User.builder().username("keeper").role("USER").build();
        when(users.findByUsername("admin")).thenReturn(Optional.of(admin));
        when(users.findByUsername("keeper")).thenReturn(Optional.of(keeper));
        MockEnvironment env = new MockEnvironment().withProperty("YUNMU_KEEPER_PASSWORD", "sample-only")
                .withProperty("YUNMU_ADMIN_PASSWORD", "sample-new");
        DataInitializer initializer = new DataInitializer(users, encoder, env);
        initializer.run();
        initializer.run();
        verify(users).save(keeper);
        verify(users, never()).save(admin);
        assertTrue(encoder.matches("sample-only", keeper.getPasswordHash()));
        LoginRequest request = new LoginRequest();
        request.setUsername(" keeper ");
        request.setPassword("sample-only");
        var result = auth.login(request);
        assertTrue(result.isSuccess());
        assertEquals("USER", jwt.getRole(jwt.parse(result.getToken())));
        request.setPortal("ADMIN");
        assertFalse(auth.login(request).isSuccess());
        request.setUsername("admin");
        request.setPassword("existing");
        assertEquals("ADMIN", auth.login(request).getRole());
    }

    @Test
    void localAccountGetsOnlyTheRequestedWorkspaceForTwelveHours() {
        ReflectionTestUtils.setField(jwt, "secret", "x".repeat(64));
        ReflectionTestUtils.setField(jwt, "expireMs", 43200000L);
        MockEnvironment env = new MockEnvironment();
        env.setActiveProfiles("dev");
        User admin = User.builder().username("admin").role("ADMIN").build();
        when(users.findByUsername("admin")).thenReturn(Optional.of(admin));
        new DataInitializer(users, encoder, env).run();
        LoginRequest req = new LoginRequest();
        req.setUsername("admin");
        req.setPassword("admin123");
        for (String portal : new String[]{"ADMIN", "USER"}) {
            req.setPortal(portal);
            var result = auth.login(req);
            assertEquals(portal, result.getRole());
            var claims = jwt.parse(result.getToken());
            assertEquals(portal, jwt.getRole(claims));
            assertEquals(43200000L, claims.getExpiration().getTime() - claims.getIssuedAt().getTime());
        }
    }

    @Test
    void missingOrIncorrectCredentialsNeverIssueAToken() {
        LoginRequest req = new LoginRequest();
        assertFalse(auth.login(req).isSuccess());
        req.setUsername("keeper");
        req.setPassword("unknown");
        assertNull(auth.login(req).getToken());
        User user = User.builder().username("keeper").role("USER").build();
        when(users.findByUsername("keeper")).thenReturn(Optional.of(user));
        assertFalse(auth.login(req).isSuccess());
        user.setPasswordHash(encoder.encode("example-password"));
        assertNull(auth.login(req).getToken());
    }
}
