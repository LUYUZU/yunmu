package com.yunmu.service.simulator;

import com.alibaba.fastjson2.JSONObject;
import com.yunmu.entity.Animal;
import com.yunmu.entity.LocationTrack;
import com.yunmu.repository.AnimalRepository;
import com.yunmu.repository.LocationTrackRepository;
import com.yunmu.service.mqtt.MqttMessageHandler;
import com.yunmu.utils.GpsUtils;
import jakarta.annotation.PreDestroy;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Random;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;

/**
 * 设备数据模拟器（演示 / 联调工具）。
 *
 * <p>用途：在没有真实项圈设备、或 MQTT broker 不可达的情况下，按设备上报协议构造数据包，
 * 并从 {@link MqttMessageHandler#handleMessage(String, String)} 注入，使数据走完整真实链路：
 *
 * <pre>
 *   模拟器 → MqttMessageHandler → Python /api/device/data 推理
 *          → Python 回调 /api/ml/callback → 入库 → WebSocket 推送前端
 * </pre>
 *
 * <p><b>定位说明</b>：本类产出的是「模拟数据」，用于功能演示与联调，
 * <b>不能作为真实现场采集数据，也不能作为模型效果验证数据</b>。正式材料中须如实标注为模拟器。
 *
 * <p>物理参数与 {@code yunmu-python/ml_models/data_collector.py} 的合成训练数据分布保持一致，
 * 以保证姿态分类结果稳定落在预期类别，避免演示时"永远只出现同一个姿态"。
 */
@Slf4j
@Service
public class DeviceSimulatorService {

    // ==================== 活动模型（与 Python 合成训练数据同分布） ====================

    /**
     * 活动档位：{accel, gyro} 的均值与标准差直接取自 data_collector.generate_synthetic_data，
     * 因此生成的样本会被姿态分类器稳定判到对应类别。
     */
    private static final class ActivityProfile {
        final String label;
        final double[] accelMean;
        final double[] accelStd;
        final double[] gyroMean;
        final double[] gyroStd;
        final int weight;
        final int minDwell;
        final int maxDwell;
        /** 0=静止 1=移动 2=跑，对应协议 move 字段 */
        final int move;

        ActivityProfile(String label,
                        double[] accelMean, double[] accelStd,
                        double[] gyroMean, double[] gyroStd,
                        int weight, int minDwell, int maxDwell, int move) {
            this.label = label;
            this.accelMean = accelMean;
            this.accelStd = accelStd;
            this.gyroMean = gyroMean;
            this.gyroStd = gyroStd;
            this.weight = weight;
            this.minDwell = minDwell;
            this.maxDwell = maxDwell;
            this.move = move;
        }
    }

    private static final Map<String, ActivityProfile> ACTIVITIES = new LinkedHashMap<>();
    private static final int TOTAL_ACTIVITY_WEIGHT;

    static {
        // 顺序即抽样优先级，权重接近真实牧场日节律（躺卧/采食占比最高）
        ACTIVITIES.put("lying", new ActivityProfile("lying",
                new double[]{0.0, 9.5, 0.5}, new double[]{0.3, 0.3, 0.3},
                new double[]{0.0, 0.0, 0.0}, new double[]{0.1, 0.1, 0.1},
                26, 8, 25, 0));
        ACTIVITIES.put("feeding", new ActivityProfile("feeding",
                new double[]{0.3, 0.6, 9.6}, new double[]{0.4, 0.4, 0.3},
                new double[]{0.1, 0.6, 0.1}, new double[]{0.2, 0.3, 0.2},
                24, 5, 15, 0));
        ACTIVITIES.put("standing", new ActivityProfile("standing",
                new double[]{0.1, 0.2, 9.7}, new double[]{0.3, 0.3, 0.3},
                new double[]{0.0, 0.0, 0.0}, new double[]{0.1, 0.1, 0.1},
                24, 4, 12, 0));
        ACTIVITIES.put("walking", new ActivityProfile("walking",
                new double[]{0.5, 0.8, 9.5}, new double[]{0.5, 0.5, 0.4},
                new double[]{0.5, 0.1, 0.1}, new double[]{0.3, 0.2, 0.2},
                20, 4, 12, 1));
        ACTIVITIES.put("running", new ActivityProfile("running",
                new double[]{1.0, 1.5, 9.3}, new double[]{0.8, 0.8, 0.6},
                new double[]{1.2, 0.3, 0.2}, new double[]{0.5, 0.3, 0.3},
                6, 2, 6, 2));

        int total = 0;
        for (ActivityProfile p : ACTIVITIES.values()) {
            total += p.weight;
        }
        TOTAL_ACTIVITY_WEIGHT = total;
    }

    /**
     * 物种「正常」生理区间。
     *
     * <p><b>必须严格落在 {@code HealthMonitoringServiceImpl.ANIMAL_NORMAL_RANGES} 之内。</b>
     * 健康模块的 {@code checkHeartRateAbnormal} / {@code checkTemperatureAbnormal} 采用
     * 严格区间判定（任一越界即生成 CRITICAL 告警），所以非异常时段必须把生理值生成在区间内，
     * 否则健康的走路 / 奔跑个体会被刷成满屏假告警——曾经就是因为把「走路 +5、奔跑 +12」的
     * 心率加到牛的上限 80 之上（可达 92），864 个回放点里刷出 400+ 条 CRITICAL。
     *
     * <p>对齐口径（HealthMonitoringServiceImpl）：
     * <ul>
     *   <li>牛 cow：心率 60~80，体温 38.0~39.5</li>
     *   <li>羊 sheep：心率 70~90，体温 38.5~40.0</li>
     * </ul>
     */
    private static final class SpeciesProfile {
        final double hrRestLo, hrRestHi;
        final double hrMoveLo, hrMoveHi;
        final double hrRunLo, hrRunHi;
        final double tempLo, tempHi;

        SpeciesProfile(double hrRestLo, double hrRestHi,
                       double hrMoveLo, double hrMoveHi,
                       double hrRunLo, double hrRunHi,
                       double tempLo, double tempHi) {
            this.hrRestLo = hrRestLo; this.hrRestHi = hrRestHi;
            this.hrMoveLo = hrMoveLo; this.hrMoveHi = hrMoveHi;
            this.hrRunLo = hrRunLo;   this.hrRunHi = hrRunHi;
            this.tempLo = tempLo;     this.tempHi = tempHi;
        }
    }

    private static final Map<String, SpeciesProfile> SPECIES = new HashMap<>();

    static {
        // 牛的取值上限刻意压在 79（<80）、体温上限压在 39.4（<39.5），留出判定余量
        SPECIES.put("cow", new SpeciesProfile(62, 72, 68, 78, 72, 79, 38.2, 39.4));
        // 羊的下限抬到 71（>70）、体温下限抬到 38.6（>38.5），避免静息即越界
        SPECIES.put("sheep", new SpeciesProfile(71, 80, 76, 85, 80, 88, 38.6, 39.9));
    }

    /** 档案中的 animal_type 可能是 cow / cattle / sheep（大小写不一），统一归一化 */
    private static String resolveSpecies(String animalType) {
        if (animalType == null) {
            return "cow";
        }
        String t = animalType.trim().toLowerCase(Locale.ROOT);
        return "sheep".equals(t) ? "sheep" : "cow";
    }

    private static SpeciesProfile speciesProfile(String species) {
        SpeciesProfile p = SPECIES.get(species);
        return p != null ? p : SPECIES.get("cow");
    }

    /** 异常类型：心率/体温越界 */
    private static final String ANOMALY_HEALTH = "HEALTH_HEAT";
    /** 异常类型：长时间躺卧不动 */
    private static final String ANOMALY_LYING = "PROLONGED_LYING";
    /** 异常类型：异常剧烈运动 */
    private static final String ANOMALY_HYPER = "HYPERACTIVE";

    /** 单个项圈的模拟运行态 */
    private static final class DeviceState {
        final String code;
        final String animalId;
        /** 物种（cow / sheep），决定正常生理区间；档案缺失时按 cow 处理 */
        final String species;
        final Random rnd;
        final AtomicLong packets = new AtomicLong();
        double lat;
        double lng;
        double heading;
        int cumulativeSteps;
        int counter;
        int battery = 100;
        int rssi = -68;
        String activity = "standing";
        int dwellLeft;
        String anomalyType;
        int anomalyLeft;
        /**
         * 本次注入与上次注入之间的秒数，用于按真实时间跨度累积步数。
         * 实时模式为 intervalMs/1000（通常 5s）；历史回放为采样间隔（可达 300s）。
         */
        double stepSeconds = 5.0;

        DeviceState(String code, String animalId, String animalType, double lat, double lng, Random rnd) {
            this.code = code;
            this.animalId = animalId;
            this.species = resolveSpecies(animalType);
            this.lat = lat;
            this.lng = lng;
            this.heading = rnd.nextDouble() * Math.PI * 2;
            this.rnd = rnd;
        }
    }

    // ==================== 依赖 ====================

    @Autowired
    private MqttMessageHandler mqttMessageHandler;

    @Autowired
    private AnimalRepository animalRepository;

    @Autowired
    private LocationTrackRepository locationTrackRepository;

    @Value("${yunmu.simulator.enabled:true}")
    private boolean enabled;

    @Value("${yunmu.simulator.default-codes:7249,7250,7251}")
    private String defaultCodes;

    @Value("${yunmu.simulator.default-interval-ms:5000}")
    private long defaultIntervalMs;

    @Value("${yunmu.simulator.default-anomaly-rate:0.06}")
    private double defaultAnomalyRate;

    private final ScheduledThreadPoolExecutor scheduler;
    private final Map<String, ScheduledFuture<?>> tasks = new ConcurrentHashMap<>();
    private final Map<String, DeviceState> states = new ConcurrentHashMap<>();
    private final Map<String, Map<String, Object>> bindings = new ConcurrentHashMap<>();

    /**
     * 项圈「通电后累计步数」的**全局唯一**计数器（key = 项圈编号）。
     *
     * 必须放在这里、由实时模拟与历史回放共用，不能让每条运行路径各持一份：
     * 协议字段 {@code bushu} 是累计值，Python 侧只维护**一个**「该设备上一次累计值」的基线。
     * 若实时模拟与回放各自从 0 开始累加，两条序列交错时，
     * Python 会把「另一条序列的累计值 − 本序列的基线」当成一次增量，
     * 于是产生上万步的幻影步数并污染 step_counts
     * （实测：同一累计值 25255 反复出现，却算出 24277 / 23673 / 20351 等不同增量）。
     */
    private final Map<String, Integer> sharedCumulativeSteps = new ConcurrentHashMap<>();

    private volatile boolean running = false;
    private volatile long intervalMs = 5000L;
    private volatile double anomalyRate = 0.0;
    private volatile long startedAtEpochMs = 0L;
    private volatile long stopAtEpochMs = 0L;
    private ScheduledFuture<?> autoStopTask;

    // ==================== 历史回放状态 ====================

    /** 回放包数上限（每设备），防止一次请求注入过多数据压垮链路 */
    private static final int BACKFILL_MAX_POINTS_PER_DEVICE = 3000;
    /** 回放时长上限（小时） */
    private static final int BACKFILL_MAX_HOURS = 168;

    private final AtomicInteger backfillThreadSeq = new AtomicInteger(1);

    /** 回放专用线程池：设备间并行、设备内串行（保证步数与位置随时间连续演进） */
    private final ExecutorService backfillExecutor = Executors.newFixedThreadPool(3, r -> {
        Thread t = new Thread(r, "device-backfill-" + backfillThreadSeq.getAndIncrement());
        t.setDaemon(true);
        return t;
    });

    /** 是否正在回放（回放期间拒绝新的回放请求，避免链路被反复灌入） */
    private volatile boolean backfilling = false;
    private final AtomicLong backfillTotal = new AtomicLong();
    private final AtomicLong backfillDone = new AtomicLong();
    private volatile long backfillStartedAtMs = 0L;
    private volatile long backfillFinishedAtMs = 0L;
    private volatile String backfillMessage = null;

    public DeviceSimulatorService() {
        AtomicInteger seq = new AtomicInteger(1);
        ThreadFactory factory = r -> {
            Thread t = new Thread(r, "device-simulator-" + seq.getAndIncrement());
            t.setDaemon(true);
            return t;
        };
        this.scheduler = new ScheduledThreadPoolExecutor(
                Math.max(2, Runtime.getRuntime().availableProcessors() / 2), factory);
        this.scheduler.setRemoveOnCancelPolicy(true);
        // 单个设备任务抛异常时不取消后续调度
        this.scheduler.setContinueExistingPeriodicTasksAfterShutdownPolicy(false);
    }

    @PreDestroy
    public void shutdown() {
        try {
            stop();
        } catch (Exception e) {
            log.warn("关闭数据模拟器时异常: {}", e.getMessage());
        }
        scheduler.shutdownNow();
        backfillExecutor.shutdownNow();
    }

    // ==================== 对外接口 ====================

    public boolean isEnabled() {
        return enabled;
    }

    public boolean isRunning() {
        return running;
    }

    /**
     * 启动模拟器（幂等：重复调用会先停掉上一轮）。
     *
     * @param codes           项圈编号列表，为空则用配置的默认值
     * @param interval        上报间隔（毫秒），最小 500
     * @param durationSeconds 自动停止时长（秒），<=0 表示不自动停止
     * @param rate            每包注入异常的概率 0~1
     * @param baseLatitude    起始纬度（可选，默认取该动物最近位置）
     * @param baseLongitude   起始经度（可选）
     */
    public synchronized Map<String, Object> start(List<String> codes, Long interval, Long durationSeconds,
                                                 Double rate, Double baseLatitude, Double baseLongitude) {
        Map<String, Object> result = new LinkedHashMap<>();

        if (!enabled) {
            result.put("success", false);
            result.put("running", false);
            result.put("message", "数据模拟器已被配置禁用（yunmu.simulator.enabled=false）");
            return result;
        }

        stop();

        List<String> targets = (codes == null || codes.isEmpty()) ? parseCodes(defaultCodes) : codes;
        if (targets.isEmpty()) {
            result.put("success", false);
            result.put("running", false);
            result.put("message", "未指定任何项圈编号");
            return result;
        }

        long iv = (interval != null && interval >= 500) ? interval : defaultIntervalMs;
        double anomaly = (rate != null && rate >= 0) ? Math.min(rate, 1.0) : defaultAnomalyRate;

        this.intervalMs = iv;
        this.anomalyRate = anomaly;
        this.startedAtEpochMs = System.currentTimeMillis();
        this.stopAtEpochMs = (durationSeconds != null && durationSeconds > 0)
                ? startedAtEpochMs + durationSeconds * 1000L
                : 0L;

        List<Map<String, Object>> devices = new ArrayList<>();
        int idx = 0;
        for (String raw : targets) {
            String code = raw == null ? "" : raw.trim();
            if (code.isEmpty()) {
                continue;
            }
            idx++;

            String animalId = null;
            String animalType = null;
            boolean bound = false;
            try {
                Optional<Animal> animal = animalRepository.findByDeviceCode(code);
                if (animal.isPresent()) {
                    animalId = animal.get().getAnimalId();
                    animalType = animal.get().getAnimalType();
                    bound = true;
                }
            } catch (Exception e) {
                log.warn("[模拟器] 查询项圈 {} 的绑定动物失败: {}", code, e.getMessage());
            }

            double[] base = resolveBaseLocation(animalId, baseLatitude, baseLongitude, idx);
            DeviceState st = new DeviceState(code, animalId, animalType, base[0], base[1],
                    new Random(31L * idx + code.hashCode()));
            states.put(code, st);

            Map<String, Object> info = new LinkedHashMap<>();
            info.put("code", code);
            info.put("animalId", animalId);
            info.put("animalType", animalType);
            info.put("bound", bound);
            info.put("baseLatitude", round(base[0], 6));
            info.put("baseLongitude", round(base[1], 6));
            devices.add(info);
            bindings.put(code, info);

            if (!bound) {
                log.warn("[模拟器] 项圈 {} 未绑定任何动物，其上报数据会被链路丢弃（请在「项圈设备」页完成绑定）", code);
            }

            long initialDelay = 200L + idx * 90L;
            tasks.put(code, scheduler.scheduleAtFixedRate(
                    () -> emit(st), initialDelay, iv, TimeUnit.MILLISECONDS));
        }

        running = !tasks.isEmpty();

        if (running && stopAtEpochMs > 0) {
            long delay = Math.max(stopAtEpochMs - System.currentTimeMillis(), 0L);
            autoStopTask = scheduler.schedule(this::stop, delay, TimeUnit.MILLISECONDS);
        }

        log.info("[模拟器] 已启动: 设备={}, 间隔={}ms, 异常概率={}, 时长={}",
                states.keySet(), iv, anomaly, stopAtEpochMs > 0 ? durationSeconds + "s" : "不限");

        result.put("success", running);
        result.put("running", running);
        result.put("intervalMs", iv);
        result.put("anomalyRate", anomaly);
        result.put("durationSeconds", durationSeconds != null ? durationSeconds : 0);
        result.put("devices", devices);
        result.put("message", running
                ? "数据模拟器已启动，数据将走完整链路（Java → Python 推理 → 回调入库 → WebSocket 推送）"
                : "没有可用项圈，模拟器未启动");
        return result;
    }

    /**
     * 停止模拟器。已入库的数据会保留。
     */
    public synchronized Map<String, Object> stop() {
        List<String> stopped = new ArrayList<>(tasks.keySet());
        tasks.values().forEach(f -> f.cancel(false));
        tasks.clear();
        if (autoStopTask != null) {
            autoStopTask.cancel(false);
            autoStopTask = null;
        }
        states.clear();
        bindings.clear();

        // 同时中止进行中的历史回放（回放循环每包检查该标志）
        backfilling = false;

        boolean wasRunning = running;
        running = false;
        stopAtEpochMs = 0L;

        if (wasRunning) {
            log.info("[模拟器] 已停止，共停止 {} 个设备: {}", stopped.size(), stopped);
        }

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("success", true);
        result.put("running", false);
        result.put("stopped", stopped);
        result.put("message", "数据模拟器已停止（已入库的数据保留在数据库中）");
        return result;
    }

    // ==================== 历史回放 ====================

    /**
     * 历史回放：按历史时间戳批量回填数据，使「趋势分析 / 历史数据 / 步数汇总」等页面
     * 在演示前就有真实链路产出的内容。
     *
     * <p>与实时模式唯一的差别是时间戳：数据同样注入
     * {@link MqttMessageHandler#handleMessage(String, String)}，因此姿态识别、异常检测、
     * 步数统计、回调入库全部走真实链路，而不是直接写库的伪造记录。
     *
     * <p><b>定位说明</b>：回放产出仍属「模拟数据」，只能表述为「数据产生方式与真实设备一致」，
     * 不得作为真实现场采集数据或模型效果验证数据。
     *
     * @param codes           项圈编号列表，为空则用配置的默认值
     * @param hours           回放过去多少小时（默认 24，上限 168）
     * @param intervalSeconds 采样间隔秒（默认 300，范围 30~3600）
     * @param rate            异常注入概率（默认 0，即只回放正常数据）
     */
    public synchronized Map<String, Object> backfill(List<String> codes, Integer hours,
                                                     Integer intervalSeconds, Double rate) {
        Map<String, Object> result = new LinkedHashMap<>();

        if (!enabled) {
            result.put("success", false);
            result.put("message", "数据模拟器已被配置禁用（yunmu.simulator.enabled=false）");
            return result;
        }
        if (backfilling) {
            result.put("success", false);
            result.put("backfilling", true);
            result.put("message", "上一次历史回放尚未结束（进度 " + backfillDone.get() + "/"
                    + backfillTotal.get() + "），请稍候");
            return result;
        }

        List<String> targets = (codes == null || codes.isEmpty()) ? parseCodes(defaultCodes) : codes;
        if (targets.isEmpty()) {
            result.put("success", false);
            result.put("message", "未指定任何项圈编号");
            return result;
        }

        int h = (hours != null && hours > 0) ? Math.min(hours, BACKFILL_MAX_HOURS) : 24;
        int ivSec = (intervalSeconds != null && intervalSeconds >= 30)
                ? Math.min(intervalSeconds, 3600) : 300;
        double anomaly = (rate != null && rate >= 0) ? Math.min(rate, 1.0) : 0.0;

        long wanted = (long) h * 3600L / ivSec;
        int points = (int) Math.min(wanted, BACKFILL_MAX_POINTS_PER_DEVICE);
        boolean capped = wanted > points;

        long nowMs = System.currentTimeMillis();
        long startMs = nowMs - (long) h * 3600_000L;
        long stepMs = (long) ivSec * 1000L;

        List<Map<String, Object>> devices = new ArrayList<>();
        List<Runnable> jobs = new ArrayList<>();
        int idx = 0;

        for (String raw : targets) {
            String code = raw == null ? "" : raw.trim();
            if (code.isEmpty()) {
                continue;
            }
            idx++;

            String animalId = null;
            String animalType = null;
            boolean bound = false;
            try {
                Optional<Animal> animal = animalRepository.findByDeviceCode(code);
                if (animal.isPresent()) {
                    animalId = animal.get().getAnimalId();
                    animalType = animal.get().getAnimalType();
                    bound = true;
                }
            } catch (Exception e) {
                log.warn("[模拟器] 回放时查询项圈 {} 的绑定动物失败: {}", code, e.getMessage());
            }

            double[] base = resolveBaseLocation(animalId, null, null, idx);
            DeviceState st = new DeviceState(code, animalId, animalType, base[0], base[1],
                    new Random(31L * idx + code.hashCode()));
            st.stepSeconds = ivSec;

            Map<String, Object> info = new LinkedHashMap<>();
            info.put("code", code);
            info.put("animalId", animalId);
            info.put("animalType", animalType);
            info.put("bound", bound);
            info.put("points", points);
            // 一并回显基准坐标：便于在启动一次耗时数分钟的回放前，
            // 先确认锚点落点正确（曾有锚点被解析成 0,0 导致整批数据落到几内亚湾）。
            info.put("baseLatitude", round(base[0], 6));
            info.put("baseLongitude", round(base[1], 6));
            devices.add(info);

            if (!bound) {
                log.warn("[模拟器] 项圈 {} 未绑定任何动物，回放数据会被链路丢弃（请在「项圈设备」页完成绑定）", code);
            }

            final int pointCount = points;
            final long fStartMs = startMs;
            final long fStepMs = stepMs;
            final double fRate = anomaly;
            jobs.add(() -> {
                try {
                    for (int i = 0; i < pointCount; i++) {
                        if (!backfilling) {
                            return; // 已被 stop() 取消
                        }
                        buildAndInject(st, fStartMs + (long) i * fStepMs, fRate, true);
                        backfillDone.incrementAndGet();
                    }
                } catch (Exception e) {
                    // 单个设备失败不应影响其他设备，也不应让 allOf 提前失败
                    log.error("[模拟器] 回放设备 {} 中断: {}", st.code, e.getMessage(), e);
                }
            });
        }

        if (jobs.isEmpty()) {
            result.put("success", false);
            result.put("message", "没有可用项圈，回放未启动");
            return result;
        }

        // 注意：必须先置 backfilling = true，再提交任务。
        // 若先提交，任务可能在标志置位前就启动，首轮循环即因 !backfilling 直接 return，
        // 表现为「回放只跑了一部分就报完成」（进度停在 1/3 之类的比例上）。
        backfillTotal.set((long) points * jobs.size());
        backfillDone.set(0L);
        backfillStartedAtMs = System.currentTimeMillis();
        backfillFinishedAtMs = 0L;
        backfillMessage = null;
        backfilling = true;

        List<CompletableFuture<Void>> futures = new ArrayList<>();
        for (Runnable job : jobs) {
            futures.add(CompletableFuture.runAsync(job, backfillExecutor));
        }

        CompletableFuture.allOf(futures.toArray(new CompletableFuture[0]))
                .whenComplete((v, ex) -> {
                    backfilling = false;
                    backfillFinishedAtMs = System.currentTimeMillis();
                    long cost = (backfillFinishedAtMs - backfillStartedAtMs) / 1000;
                    if (ex != null) {
                        backfillMessage = "回放中断: " + ex.getMessage();
                        log.error("[模拟器] 历史回放异常结束", ex);
                    } else {
                        backfillMessage = "回放完成";
                        log.info("[模拟器] 历史回放完成: 设备={}, 每设备={} 点, 共 {} 包, 耗时 {}s",
                                devices.size(), points, backfillDone.get(), cost);
                    }
                });

        log.info("[模拟器] 历史回放已启动: 过去 {} 小时, 间隔 {}s, 设备={}, 每设备 {} 点{}",
                h, ivSec, devices.size(), points, capped ? "（已按单设备上限截断）" : "");

        result.put("success", true);
        result.put("backfilling", true);
        result.put("hours", h);
        result.put("intervalSeconds", ivSec);
        result.put("anomalyRate", anomaly);
        result.put("pointsPerDevice", points);
        result.put("totalPoints", backfillTotal.get());
        result.put("truncated", capped);
        result.put("devices", devices);
        result.put("message", "历史回放已启动，数据将走完整链路（Java → Python 推理 → 回调入库 → WebSocket 推送）");
        return result;
    }

    /**
     * 查询模拟器运行状态（前端用来同步按钮状态，刷新页面后不丢）。
     */
    public Map<String, Object> status() {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("success", true);
        result.put("enabled", enabled);
        result.put("running", running);
        result.put("intervalMs", running ? intervalMs : 0L);
        result.put("anomalyRate", running ? anomalyRate : 0.0);
        result.put("startedAt", startedAtEpochMs > 0 ? startedAtEpochMs : null);
        result.put("stopAt", stopAtEpochMs > 0 ? stopAtEpochMs : null);
        result.put("uptimeSeconds", (running && startedAtEpochMs > 0)
                ? (System.currentTimeMillis() - startedAtEpochMs) / 1000 : 0L);
        result.put("backfilling", backfilling);
        result.put("backfillDone", backfillDone.get());
        result.put("backfillTotal", backfillTotal.get());
        result.put("backfillMessage", backfillMessage);
        result.put("backfillFinishedAt", backfillFinishedAtMs > 0 ? backfillFinishedAtMs : null);

        List<Map<String, Object>> devices = new ArrayList<>();
        states.forEach((code, st) -> {
            Map<String, Object> m = new LinkedHashMap<>();
            Map<String, Object> info = bindings.get(code);
            if (info != null) {
                m.putAll(info);
            }
            m.put("activity", st.activity);
            m.put("packetsSent", st.packets.get());
            m.put("anomaly", st.anomalyType);
            m.put("cumulativeSteps", st.cumulativeSteps);
            m.put("battery", st.battery);
            m.put("signal", st.rssi);
            devices.add(m);
        });
        result.put("devices", devices);
        return result;
    }

    // ==================== 数据生成 ====================

    /** 实时模式：按当前时间生成并向链路注入一包数据 */
    private void emit(DeviceState d) {
        if (!running) {
            return;
        }
        buildAndInject(d, System.currentTimeMillis(), anomalyRate);
    }

    /**
     * 生成一包数据并注入链路（实时与历史回放共用）。
     *
     * <p>历史回放之所以无需改动链路代码：{@link MqttMessageHandler} 解析时间戳时优先读 payload 的
     * {@code ts} 字段，并据此写入 sensor_data.timestamp、同时透传给 Python 端；
     * 因此只需把 ts 设为历史时刻，入库数据的时间分布即为历史分布。
     *
     * @param timestampMs 该包的时间戳（毫秒）
     * @param rate        异常注入概率
     */
    private void buildAndInject(DeviceState d, long timestampMs, double rate) {
        buildAndInject(d, timestampMs, rate, false);
    }

    /**
     * 生成一包数据并注入链路。
     *
     * @param timestampMs 该包的时间戳（毫秒）
     * @param rate        异常注入概率
     * @param ordered     true = 保序同步注入（历史回放）；false = 异步注入（实时模拟）
     * @see #buildAndInject(DeviceState, long, double)
     */
    private void buildAndInject(DeviceState d, long timestampMs, double rate, boolean ordered) {
        try {
            tickAnomaly(d, rate);

            // ---- 1. 活动状态机（含驻留时长，避免每包乱跳） ----
            String forced = null;
            if (ANOMALY_LYING.equals(d.anomalyType)) {
                forced = "lying";
            } else if (ANOMALY_HYPER.equals(d.anomalyType)) {
                forced = "running";
            }

            if (forced != null) {
                d.activity = forced;
                d.dwellLeft = Math.max(d.anomalyLeft, 1);
            } else if (d.dwellLeft <= 0) {
                d.activity = pickActivity(d.rnd);
                ActivityProfile np = ACTIVITIES.get(d.activity);
                d.dwellLeft = np.minDwell + d.rnd.nextInt(Math.max(1, np.maxDwell - np.minDwell + 1));
            }
            if (d.dwellLeft > 0) {
                d.dwellLeft--;
            }

            ActivityProfile profile = ACTIVITIES.get(d.activity);

            // ---- 2. 六轴数据（按活动档位采样） ----
            double ax = gauss(d.rnd, profile.accelMean[0], profile.accelStd[0]);
            double ay = gauss(d.rnd, profile.accelMean[1], profile.accelStd[1]);
            double az = gauss(d.rnd, profile.accelMean[2], profile.accelStd[2]);
            double gx = gauss(d.rnd, profile.gyroMean[0], profile.gyroStd[0]);
            double gy = gauss(d.rnd, profile.gyroMean[1], profile.gyroStd[1]);
            double gz = gauss(d.rnd, profile.gyroMean[2], profile.gyroStd[2]);

            // ---- 3. 生理指标 ----
            // 非异常时段必须落在该物种的正常区间内（否则健康模块会判为 CRITICAL 假告警），
            // 异常时段则必须高于两个物种的上限，确保牛/羊都能被判出来。
            SpeciesProfile sp = speciesProfile(d.species);
            boolean heat = ANOMALY_HEALTH.equals(d.anomalyType);
            double heartRate;
            double temperature;
            if (heat) {
                // 注意：Java filterAbnormalData 会丢弃 心率<40或>120、体温<35或>42 的包，
                // 因此异常值必须落在这个区间内，否则整包数据会被静默过滤。
                // 下限 96 高于牛上限 80 与羊上限 90；体温下限 40.3 高于牛上限 39.5 与羊上限 40.0。
                heartRate = 96 + d.rnd.nextDouble() * 19;       // 96~115
                temperature = 40.3 + d.rnd.nextDouble() * 0.9;  // 40.3~41.2
            } else {
                double lo, hi;
                if (profile.move == 2) {        // 奔跑
                    lo = sp.hrRunLo;  hi = sp.hrRunHi;
                } else if (profile.move == 1) { // 行走
                    lo = sp.hrMoveLo; hi = sp.hrMoveHi;
                } else {                        // 静止
                    lo = sp.hrRestLo; hi = sp.hrRestHi;
                }
                heartRate = lo + d.rnd.nextDouble() * (hi - lo);
                temperature = sp.tempLo + d.rnd.nextDouble() * (sp.tempHi - sp.tempLo);
            }

            // ---- 4. 累计步数（协议语义：通电后累计，按时间跨度累积而非按包数） ----
            // 实时模式间隔 5s → 约 1~3 步/包；历史回放间隔 300s → 约 90~170 步/包。
            // 若仍按包累加，回放几百包只能涨几百步，日步数会明显偏离真实放牧水平。
            if (profile.move > 0) {
                double perSec = (profile.move == 2)
                        ? 1.00 + d.rnd.nextDouble() * 0.80   // 奔跑 1.00~1.80 步/秒
                        : 0.30 + d.rnd.nextDouble() * 0.25;  // 行走 0.30~0.55 步/秒
                int inc = Math.max(1, (int) Math.round(Math.max(1.0, d.stepSeconds) * perSec));
                // 累加到「按项圈全局唯一」的计数器上（实时模拟与历史回放共用）。
                // 各跑各的会让 bushu 出现两条互相穿插的序列，Python 差分时把差值放大成幻影步数。
                d.cumulativeSteps = sharedCumulativeSteps.merge(d.code, inc, Integer::sum);
            } else {
                // 静止时 bushu 必须保持「当前累计值」，绝不能回落成 0：
                // 否则累计值出现一次假回退，随后第一个移动包会被算成「0 → 累计值」的巨额增量。
                Integer shared = sharedCumulativeSteps.get(d.code);
                if (shared != null) d.cumulativeSteps = shared;
            }
            d.counter++;

            // ---- 5. 位置游走 ----
            double stepDeg = (profile.move == 2) ? 6.0e-5 : (profile.move == 1 ? 2.0e-5 : 0.0);
            if (stepDeg > 0) {
                d.heading += (d.rnd.nextDouble() - 0.5) * 0.4;
                d.lat += Math.cos(d.heading) * stepDeg;
                d.lng += Math.sin(d.heading) * stepDeg;
            }

            // ---- 6. 电量缓降、信号强度随机游走 ----
            if (d.counter % 60 == 0 && d.battery > 15) {
                d.battery--;
            }
            d.rssi = (int) clamp(d.rssi + (d.rnd.nextInt(5) - 2), -92, -55);

            // ---- 7. 组装协议报文并注入 ----
            JSONObject payload = new JSONObject();
            payload.put("code", toCodeValue(d.code));
            // 协议约定：JD/WD 为 NMEA 度分格式（DDMM.MMMM），与 Python 侧 _parse_gga 一致。
            // 接收端 GpsUtils.degreeMinuteToDecimal 会按度分解析，因此这里必须用同一个约定输出；
            // 若直接发十进制（如 91.100000），会被当成 91°10.0000′ 再除以 60，坐标将落到几内亚湾。
            payload.put("JD", GpsUtils.decimalToDegreeMinute(d.lng));
            payload.put("WD", GpsUtils.decimalToDegreeMinute(d.lat));
            payload.put("move", profile.move);
            payload.put("bushu", d.cumulativeSteps);
            payload.put("counter", d.counter);
            payload.put("ax", round(ax, 3));
            payload.put("ay", round(ay, 3));
            payload.put("az", round(az, 3));
            payload.put("gx", round(gx, 3));
            payload.put("gy", round(gy, 3));
            payload.put("gz", round(gz, 3));
            payload.put("heart_rate", (int) Math.round(heartRate));
            payload.put("temp", round(temperature, 1));
            payload.put("bat", d.battery);
            payload.put("signal", d.rssi);
            payload.put("ts", timestampMs);

            // 历史回放必须保序注入：异步入口在突发注入时队列溢出，
            // CallerRunsPolicy 会让新包插队到最多 200 个旧包之前，
            // 使「累计步数」在 Python 侧乱序到达并算出幻影增量。
            if (ordered) {
                mqttMessageHandler.handleMessageSync(d.code, payload.toJSONString());
            } else {
                mqttMessageHandler.handleMessage(d.code, payload.toJSONString());
            }
            long n = d.packets.incrementAndGet();
            if (n == 1 || n % 20 == 0) {
                log.info("[模拟器] 项圈 {} 已上报 {} 包（活动={}, 姿态档={}, 心率={}, 体温={}, 累计步数={}, 异常={}）",
                        d.code, n, profile.move, d.activity,
                        (int) Math.round(heartRate), round(temperature, 1),
                        d.cumulativeSteps, d.anomalyType == null ? "无" : d.anomalyType);
            }

        } catch (Exception e) {
            log.error("[模拟器] 生成/注入数据失败: code={}", d.code, e);
        }
    }

    /** 异常 episode 的启停维护 */
    private void tickAnomaly(DeviceState d, double rate) {
        if (d.anomalyLeft > 0) {
            d.anomalyLeft--;
            return;
        }
        if (d.anomalyType != null) {
            log.info("[模拟器] 项圈 {} 异常结束: {}", d.code, d.anomalyType);
            d.anomalyType = null;
            d.dwellLeft = 0;
        }
        if (rate > 0 && d.rnd.nextDouble() < rate) {
            d.anomalyType = pickAnomaly(d.rnd);
            d.anomalyLeft = 6 + d.rnd.nextInt(9);
            log.info("[模拟器] 项圈 {} 注入异常: {}（持续 {} 包）", d.code, d.anomalyType, d.anomalyLeft);
        }
    }

    private String pickAnomaly(Random rnd) {
        int r = rnd.nextInt(10);
        if (r < 5) {
            return ANOMALY_HEALTH;
        }
        if (r < 8) {
            return ANOMALY_LYING;
        }
        return ANOMALY_HYPER;
    }

    private String pickActivity(Random rnd) {
        int r = rnd.nextInt(TOTAL_ACTIVITY_WEIGHT);
        int acc = 0;
        for (ActivityProfile p : ACTIVITIES.values()) {
            acc += p.weight;
            if (r < acc) {
                return p.label;
            }
        }
        return "standing";
    }

    // ==================== 工具方法 ====================

    private List<String> parseCodes(String csv) {
        List<String> list = new ArrayList<>();
        if (csv == null || csv.isBlank()) {
            return list;
        }
        for (String part : csv.split(",")) {
            String s = part.trim();
            if (!s.isEmpty()) {
                list.add(s);
            }
        }
        return list;
    }

    /**
     * 起始坐标：优先用请求指定值 → 该动物最近一次位置 → 默认高原牧场基准点。
     */
    private double[] resolveBaseLocation(String animalId, Double reqLat, Double reqLng, int idx) {
        if (reqLat != null && reqLng != null) {
            return new double[]{reqLat, reqLng};
        }
        if (animalId != null && !animalId.isEmpty()) {
            try {
                Optional<LocationTrack> last = locationTrackRepository.findLatestByAnimalId(animalId);
                if (last.isPresent()) {
                    Double lat = last.get().getLatitude();
                    Double lng = last.get().getLongitude();
                    if (lat != null && lng != null) {
                        return new double[]{lat, lng};
                    }
                }
            } catch (Exception e) {
                log.debug("[模拟器] 读取动物 {} 最近位置失败，使用默认基准点: {}", animalId, e.getMessage());
            }
        }
        return new double[]{29.6500 + (idx - 1) * 0.0015, 91.1000 - (idx - 1) * 0.0010};
    }

    /** code 按协议为数字，非数字时原样作为字符串上报 */
    private Object toCodeValue(String code) {
        if (code != null && code.matches("\\d+")) {
            try {
                return Long.parseLong(code);
            } catch (NumberFormatException ignored) {
                // 超出 long 范围则退回字符串
            }
        }
        return code;
    }

    private static double gauss(Random rnd, double mean, double std) {
        return mean + rnd.nextGaussian() * std;
    }

    private static double clamp(double v, double min, double max) {
        return Math.max(min, Math.min(max, v));
    }

    private static double round(double v, int scale) {
        double f = Math.pow(10, scale);
        return Math.round(v * f) / f;
    }
}
