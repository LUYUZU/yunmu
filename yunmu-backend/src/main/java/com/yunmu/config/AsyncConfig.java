package com.yunmu.config;

import lombok.extern.slf4j.Slf4j;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * 异步任务线程池配置。
 *
 * 背景：原实现使用 CompletableFuture.runAsync（默认 ForkJoinPool.commonPool），存在两个问题：
 *   1) 公共池不可控，慢任务（如远程 HTTP 调用）会拖垮其它并行流任务；
 *   2) 无监控、无优雅关闭。
 * 这里提供有界队列 + CallerRunsPolicy 的独立线程池，形成自然背压。
 */
@Slf4j
@Configuration
public class AsyncConfig {

    @Bean(name = "analysisExecutor", destroyMethod = "shutdown")
    public ExecutorService analysisExecutor() {
        AtomicInteger seq = new AtomicInteger(1);
        ThreadFactory factory = r -> {
            Thread t = new Thread(r, "yunmu-analysis-" + seq.getAndIncrement());
            t.setDaemon(true);
            return t;
        };
        return new ThreadPoolExecutor(
                4, 8,
                60L, TimeUnit.SECONDS,
                new ArrayBlockingQueue<>(500),
                factory,
                new ThreadPoolExecutor.CallerRunsPolicy());
    }
}
