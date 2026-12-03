// DeviceController.java
package com.yunmu.controller;

import com.yunmu.entity.Animal;
import com.yunmu.repository.AnimalRepository;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.*;

/**
 * 项圈设备管理接口
 * 项圈可换绑：同一项圈既可用于牛也可用于羊；
 * 设备列表按 device_id 聚合 sensor_data 最近一条记录，
 * 绑定关系统一从 animals 档案（device_code）读取，禁止用 ID 前缀推断。
 */
@Slf4j
@RestController
@RequestMapping("/api/devices")
@CrossOrigin(origins = "*")
@PreAuthorize("hasRole('ADMIN')")
public class DeviceController {

    @Autowired
    private AnimalRepository animalRepository;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    /**
     * 设备列表：按 device_id 聚合 sensor_data 最近一条记录
     * 返回项圈号、最新电量(batteryLevel)、信号强度(signalStrength)、最后上报时间、
     * 当前绑定动物（boundAnimalId + species），未绑定则为 null。
     */
    @GetMapping
    public List<Map<String, Object>> listDevices() {
        List<Map<String, Object>> devices = new ArrayList<>();

        // 1. 从 sensor_data 按 device_id 聚合最近一条记录
        String sql = "SELECT s.[device_id] AS device_id, s.[timestamp] AS ts, " +
                "s.[battery_level] AS battery_level, s.[signal_strength] AS signal_strength " +
                "FROM [sensor_data] s INNER JOIN (" +
                "  SELECT [device_id], MAX([timestamp]) AS max_ts FROM [sensor_data] " +
                "  WHERE [device_id] IS NOT NULL AND LTRIM(RTRIM([device_id])) <> '' " +
                "  GROUP BY [device_id]" +
                ") latest ON s.[device_id] = latest.[device_id] AND s.[timestamp] = latest.max_ts";
        List<Map<String, Object>> rows;
        try {
            rows = jdbcTemplate.queryForList(sql);
        } catch (Exception e) {
            log.error("按 device_id 聚合 sensor_data 查询失败（可能表结构尚未包含新列）: {}", e.getMessage());
            rows = new ArrayList<>();
        }

        Set<String> seen = new HashSet<>();
        for (Map<String, Object> row : rows) {
            String deviceId = String.valueOf(row.get("device_id"));
            if (deviceId == null || "null".equals(deviceId) || deviceId.isEmpty()) continue;
            if (!seen.add(deviceId)) continue; // 同一设备同一时刻多条记录时去重

            Map<String, Object> device = new HashMap<>();
            device.put("deviceId", deviceId);
            device.put("batteryLevel", row.get("battery_level"));
            device.put("signalStrength", row.get("signal_strength"));
            device.put("lastReportTime", formatEpochSeconds(row.get("ts")));
            device.put("boundAnimalId", null);
            device.put("species", null);
            devices.add(device);
        }

        // 2. 从 animals 档案读取绑定关系（device_code -> animal）
        Map<String, Animal> boundAnimals = new HashMap<>();
        for (Animal a : animalRepository.findBoundAnimals()) {
            boundAnimals.put(a.getDeviceCode(), a);
        }

        // 3. 合并：sensor_data 有上报的设备 + animals 已绑定但可能尚未上报的设备
        Set<String> merged = new HashSet<>();
        for (Map<String, Object> device : devices) {
            merged.add(String.valueOf(device.get("deviceId")));
            Animal animal = boundAnimals.get(String.valueOf(device.get("deviceId")));
            if (animal != null) {
                device.put("boundAnimalId", animal.getAnimalId());
                device.put("species", animal.getAnimalType());
            }
        }
        for (Map.Entry<String, Animal> entry : boundAnimals.entrySet()) {
            if (!merged.contains(entry.getKey())) {
                Map<String, Object> device = new HashMap<>();
                device.put("deviceId", entry.getKey());
                device.put("batteryLevel", null);
                device.put("signalStrength", null);
                device.put("lastReportTime", null);
                device.put("boundAnimalId", entry.getValue().getAnimalId());
                device.put("species", entry.getValue().getAnimalType());
                devices.add(device);
            }
        }

        devices.sort(Comparator.comparing(d -> String.valueOf(d.get("deviceId"))));
        return devices;
    }

    /**
     * 可绑定动物候选列表：未绑定任何项圈的动物 + 已绑定当前项圈的动物（用于换绑下拉）
     */
    @GetMapping("/candidates")
    public List<Map<String, Object>> listCandidates(@RequestParam(required = false) String deviceId) {
        List<Map<String, Object>> result = new ArrayList<>();
        for (Animal a : animalRepository.findAll()) {
            boolean unbound = a.getDeviceCode() == null || a.getDeviceCode().isEmpty();
            boolean boundToThis = deviceId != null && deviceId.equals(a.getDeviceCode());
            if (unbound || boundToThis) {
                Map<String, Object> item = new HashMap<>();
                item.put("animalId", a.getAnimalId());
                item.put("species", a.getAnimalType());
                item.put("breed", a.getBreed());
                result.add(item);
            }
        }
        result.sort(Comparator.comparing(a -> String.valueOf(a.get("animalId"))));
        return result;
    }

    /**
     * 绑定/换绑：事务内先解绑旧动物（device_code 置 NULL），再绑定新动物，保证原子性。
     * 只允许绑定未绑定其他项圈的动物（已绑定当前项圈视为幂等）。
     */
    @PostMapping("/{deviceId}/bind")
    @Transactional
    public Map<String, Object> bindDevice(@PathVariable String deviceId,
                                          @RequestBody(required = false) Map<String, Object> body) {
        Map<String, Object> resp = new HashMap<>();
        try {
            String animalId = body != null && body.get("animalId") != null
                    ? String.valueOf(body.get("animalId")).trim() : null;
            if (deviceId == null || deviceId.isEmpty()) {
                resp.put("success", false);
                resp.put("message", "项圈号(deviceId)不能为空");
                return resp;
            }
            if (animalId == null || animalId.isEmpty()) {
                resp.put("success", false);
                resp.put("message", "动物ID(animalId)不能为空");
                return resp;
            }

            // 1. 校验目标动物存在
            Animal target = animalRepository.findById(animalId).orElse(null);
            if (target == null) {
                resp.put("success", false);
                resp.put("message", "动物不存在: " + animalId);
                return resp;
            }

            // 2. 只允许绑定未绑定其他项圈的动物（已绑定当前项圈视为幂等）
            if (target.getDeviceCode() != null && !target.getDeviceCode().isEmpty()
                    && !deviceId.equals(target.getDeviceCode())) {
                resp.put("success", false);
                resp.put("message", "动物 " + animalId + " 已绑定项圈 " + target.getDeviceCode() + "，请先解绑");
                return resp;
            }

            // 3. 解绑旧动物（若有其他动物绑定了当前项圈）
            Animal old = animalRepository.findByDeviceCode(deviceId).orElse(null);
            if (old != null && !old.getAnimalId().equals(animalId)) {
                old.setDeviceCode(null);
                animalRepository.save(old);
                log.info("项圈 {} 换绑：已解绑旧动物 {}", deviceId, old.getAnimalId());
            }

            // 4. 绑定新动物
            target.setDeviceCode(deviceId);
            animalRepository.save(target);

            resp.put("success", true);
            resp.put("message", "绑定成功");
            resp.put("deviceId", deviceId);
            resp.put("animalId", target.getAnimalId());
            resp.put("species", target.getAnimalType());
        } catch (Exception e) {
            log.error("绑定设备失败: {}", e.getMessage(), e);
            resp.put("success", false);
            resp.put("message", "绑定失败: " + e.getMessage());
        }
        return resp;
    }

    /**
     * 解绑：将当前绑定该项圈的动物 device_code 置 NULL
     */
    @PostMapping("/{deviceId}/unbind")
    @Transactional
    public Map<String, Object> unbindDevice(@PathVariable String deviceId) {
        Map<String, Object> resp = new HashMap<>();
        try {
            Animal animal = animalRepository.findByDeviceCode(deviceId).orElse(null);
            if (animal == null) {
                resp.put("success", true);
                resp.put("message", "该项圈当前未绑定任何动物");
                return resp;
            }
            animal.setDeviceCode(null);
            animalRepository.save(animal);
            resp.put("success", true);
            resp.put("message", "解绑成功");
            resp.put("deviceId", deviceId);
            resp.put("animalId", animal.getAnimalId());
        } catch (Exception e) {
            log.error("解绑设备失败: {}", e.getMessage(), e);
            resp.put("success", false);
            resp.put("message", "解绑失败: " + e.getMessage());
        }
        return resp;
    }

    /**
     * sensor_data.timestamp 为 Unix 秒（bigint），统一格式化为东八区时间字符串
     */
    private String formatEpochSeconds(Object ts) {
        if (ts == null) return null;
        try {
            long epochSeconds = Long.parseLong(String.valueOf(ts));
            if (epochSeconds <= 0) return null;
            return LocalDateTime.ofInstant(Instant.ofEpochSecond(epochSeconds), ZoneOffset.ofHours(8)).toString();
        } catch (Exception e) {
            return null;
        }
    }
}
