package com.yunmu.controller;

import com.yunmu.dto.SimulatorRequestDTO;
import com.yunmu.service.simulator.DeviceSimulatorService;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.ResponseEntity;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.web.bind.annotation.CrossOrigin;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

/**
 * 设备数据模拟器控制接口。
 *
 * <p>用于演示与联调：前端「启动数据模拟器」按钮调用本接口后，后端按设备上报协议
 * 生成数据包并注入 MQTT 消息处理入口，数据随后走完整真实链路
 * （Java 解析 → Python 推理 → 回调入库 → WebSocket 推送）。
 *
 * <p><b>定位说明</b>：产出的是模拟数据，仅用于功能演示，不得作为真实现场数据使用。
 */
@Slf4j
@RestController
@RequestMapping("/api/simulator")
@CrossOrigin(origins = "*")
@PreAuthorize("hasRole('ADMIN')")
public class SimulatorController {

    @Autowired
    private DeviceSimulatorService deviceSimulatorService;

    /**
     * 启动模拟器。
     *
     * <p>请求体可省略，全部字段都有默认值：
     * <pre>
     * { "codes": ["7249","7250","7251"], "intervalMs": 5000,
     *   "durationSeconds": 0, "anomalyRate": 0.06 }
     * </pre>
     */
    @PostMapping("/start")
    public ResponseEntity<Map<String, Object>> start(@RequestBody(required = false) SimulatorRequestDTO request) {
        SimulatorRequestDTO req = request != null ? request : new SimulatorRequestDTO();
        Map<String, Object> result = deviceSimulatorService.start(
                req.getCodes(),
                req.getIntervalMs(),
                req.getDurationSeconds(),
                req.getAnomalyRate(),
                req.getBaseLatitude(),
                req.getBaseLongitude());

        if (!Boolean.TRUE.equals(result.get("running"))) {
            log.warn("数据模拟器启动未生效: {}", result.get("message"));
            return ResponseEntity.badRequest().body(result);
        }
        return ResponseEntity.ok(result);
    }

    /** 停止模拟器（已入库的数据保留） */
    @PostMapping("/stop")
    public ResponseEntity<Map<String, Object>> stop() {
        return ResponseEntity.ok(deviceSimulatorService.stop());
    }

    /** 查询运行状态，供前端刷新页面后同步按钮状态 */
    @GetMapping("/status")
    public ResponseEntity<Map<String, Object>> status() {
        return ResponseEntity.ok(deviceSimulatorService.status());
    }

    /**
     * 历史回放：按历史时间戳回填过去一段时间的数据，使趋势分析 / 历史数据 / 步数汇总等页面
     * 在演示前就具备真实链路产出的内容。
     *
     * <p>请求体可省略，默认回放过去 24 小时、每 5 分钟一个采样点：
     * <pre>
     * { "codes": ["7249","7250","7251"], "backfillHours": 24,
     *   "backfillIntervalSeconds": 300, "anomalyRate": 0 }
     * </pre>
     *
     * <p>回放数据同样注入 MQTT 消息处理入口并走完整链路，因此需要后端与 Python 服务均在运行；
     * 执行期间可通过 GET /api/simulator/status 查看 backfillDone / backfillTotal 进度。
     */
    @PostMapping("/backfill")
    public ResponseEntity<Map<String, Object>> backfill(@RequestBody(required = false) SimulatorRequestDTO request) {
        SimulatorRequestDTO req = request != null ? request : new SimulatorRequestDTO();
        Map<String, Object> result = deviceSimulatorService.backfill(
                req.getCodes(),
                req.getBackfillHours(),
                req.getBackfillIntervalSeconds(),
                req.getAnomalyRate());

        if (!Boolean.TRUE.equals(result.get("success"))) {
            log.warn("历史回放未启动: {}", result.get("message"));
            return ResponseEntity.badRequest().body(result);
        }
        return ResponseEntity.ok(result);
    }
}
