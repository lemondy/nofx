package ai.qora.mobile.data.network

import ai.qora.mobile.data.model.AccountInfo
import ai.qora.mobile.data.model.ActionMessageResponse
import ai.qora.mobile.data.model.ApiResult
import ai.qora.mobile.data.model.ClosePositionRequest
import ai.qora.mobile.data.model.CodeReviewsResponse
import ai.qora.mobile.data.model.DecisionRecord
import ai.qora.mobile.data.model.EquityPoint
import ai.qora.mobile.data.model.FactorMiningOverview
import ai.qora.mobile.data.model.FundsOverview
import ai.qora.mobile.data.model.HealthResponse
import ai.qora.mobile.data.model.LoginRequest
import ai.qora.mobile.data.model.LoginResponse
import ai.qora.mobile.data.model.OpenPosition
import ai.qora.mobile.data.model.PositionHistoryResponse
import ai.qora.mobile.data.model.PromotionLifecycleResponse
import ai.qora.mobile.data.model.QoraApiException
import ai.qora.mobile.data.model.RiskStatus
import ai.qora.mobile.data.model.TelegramHistoryResponse
import ai.qora.mobile.data.model.TraderSummary
import ai.qora.mobile.data.model.parseApiErrorBody
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.serialization.KSerializer
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.nullable
import kotlinx.serialization.json.Json
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

class QoraApiClient(
    private val onUnauthorized: (() -> Unit)? = null,
) {
    private val json = Json {
        ignoreUnknownKeys = true
        coerceInputValues = true
        isLenient = true
    }

    private val client = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(25, TimeUnit.SECONDS)
        .writeTimeout(15, TimeUnit.SECONDS)
        .retryOnConnectionFailure(true)
        .build()

    @Volatile
    var baseUrl: String = ""
        private set

    @Volatile
    private var authToken: String? = null

    fun configure(serverUrl: String, token: String?) {
        baseUrl = normalizeBaseUrl(serverUrl)
        authToken = token?.takeIf { it.isNotBlank() }
    }

    fun updateToken(token: String?) {
        authToken = token?.takeIf { it.isNotBlank() }
    }

    suspend fun health(serverUrlOverride: String? = null): ApiResult<HealthResponse> {
        val targetBase = normalizeBaseUrl(serverUrlOverride ?: baseUrl)
        return executeGet(
            base = targetBase,
            pathSegments = listOf("api", "health"),
            serializer = HealthResponse.serializer(),
            requireAuth = false,
        )
    }

    suspend fun login(
        serverUrl: String,
        email: String,
        password: String,
    ): ApiResult<LoginResponse> {
        val targetBase = normalizeBaseUrl(serverUrl)
        val payload = json.encodeToString(
            LoginRequest.serializer(),
            LoginRequest(email = email.trim(), password = password),
        )
        return executePost(
            base = targetBase,
            pathSegments = listOf("api", "login"),
            bodyJson = payload,
            serializer = LoginResponse.serializer(),
            requireAuth = false,
        )
    }

    suspend fun getMyTraders(): ApiResult<List<TraderSummary>> {
        val result = executeGet(
            base = baseUrl,
            pathSegments = listOf("api", "my-traders"),
            serializer = ListSerializer(TraderSummary.serializer()).nullable,
        )
        return ApiResult(
            data = result.data.orEmpty(),
            isStale = result.isStale,
            cachedAt = result.cachedAt,
        )
    }

    suspend fun getAccount(traderId: String): ApiResult<AccountInfo> = executeGet(
        base = baseUrl,
        pathSegments = listOf("api", "account"),
        queryParams = mapOf("trader_id" to traderId),
        serializer = AccountInfo.serializer(),
    )

    suspend fun getPositions(traderId: String): ApiResult<List<OpenPosition>> {
        val result = executeGet(
            base = baseUrl,
            pathSegments = listOf("api", "positions"),
            queryParams = mapOf("trader_id" to traderId),
            serializer = ListSerializer(OpenPosition.serializer()).nullable,
        )
        return ApiResult(
            data = result.data.orEmpty(),
            isStale = result.isStale,
            cachedAt = result.cachedAt,
        )
    }

    suspend fun getPositionHistory(
        traderId: String,
        limit: Int = 50,
    ): ApiResult<PositionHistoryResponse> = executeGet(
        base = baseUrl,
        pathSegments = listOf("api", "positions", "history"),
        queryParams = mapOf(
            "trader_id" to traderId,
            "limit" to limit.coerceIn(1, 500).toString(),
        ),
        serializer = PositionHistoryResponse.serializer(),
    )

    suspend fun getRiskStatus(traderId: String): ApiResult<RiskStatus> = executeGet(
        base = baseUrl,
        pathSegments = listOf("api", "risk-status"),
        queryParams = mapOf("trader_id" to traderId),
        serializer = RiskStatus.serializer(),
    )

    suspend fun getEquityHistory(traderId: String): ApiResult<List<EquityPoint>> {
        val result = executeGet(
            base = baseUrl,
            pathSegments = listOf("api", "equity-history"),
            queryParams = mapOf("trader_id" to traderId),
            serializer = ListSerializer(EquityPoint.serializer()).nullable,
        )
        return ApiResult(
            data = result.data.orEmpty(),
            isStale = result.isStale,
            cachedAt = result.cachedAt,
        )
    }

    suspend fun getFundsOverview(
        days: Int = 90,
        includePaper: Boolean = false,
    ): ApiResult<FundsOverview> = executeGet(
        base = baseUrl,
        pathSegments = listOf("api", "funds", "overview"),
        queryParams = mapOf(
            "days" to days.coerceIn(1, 365).toString(),
            "include_paper" to if (includePaper) "1" else "0",
            "tz" to "Asia/Shanghai",
        ),
        serializer = FundsOverview.serializer(),
    )

    suspend fun getLatestDecisions(
        traderId: String,
        limit: Int = 20,
    ): ApiResult<List<DecisionRecord>> {
        val result = executeGet(
            base = baseUrl,
            pathSegments = listOf("api", "decisions", "latest"),
            queryParams = mapOf(
                "trader_id" to traderId,
                "limit" to limit.coerceIn(1, 100).toString(),
            ),
            serializer = ListSerializer(DecisionRecord.serializer()).nullable,
        )
        return ApiResult(
            data = result.data.orEmpty(),
            isStale = result.isStale,
            cachedAt = result.cachedAt,
        )
    }

    suspend fun getTelegramHistory(
        days: Int = 7,
        limit: Int = 100,
        kind: String = "",
    ): ApiResult<TelegramHistoryResponse> {
        val params = buildMap {
            put("days", days.coerceIn(1, 7).toString())
            put("limit", limit.coerceIn(1, 200).toString())
            if (kind.isNotBlank()) {
                put("kind", kind)
            }
        }
        return executeGet(
            base = baseUrl,
            pathSegments = listOf("api", "telegram", "history"),
            queryParams = params,
            serializer = TelegramHistoryResponse.serializer(),
        )
    }

    suspend fun getFactorMiningOverview(): ApiResult<FactorMiningOverview> = executeGet(
        base = baseUrl,
        pathSegments = listOf("api", "factor-mining", "overview"),
        serializer = FactorMiningOverview.serializer(),
    )

    suspend fun getPromotionLifecycle(): ApiResult<PromotionLifecycleResponse> = executeGet(
        base = baseUrl,
        pathSegments = listOf("api", "promotion", "lifecycle"),
        serializer = PromotionLifecycleResponse.serializer(),
    )

    suspend fun getCodeReviews(): ApiResult<CodeReviewsResponse> = executeGet(
        base = baseUrl,
        pathSegments = listOf("api", "code-reviews"),
        serializer = CodeReviewsResponse.serializer(),
    )

    suspend fun startTrader(traderId: String): ApiResult<ActionMessageResponse> = executePost(
        base = baseUrl,
        pathSegments = listOf("api", "traders", traderId, "start"),
        bodyJson = null,
        serializer = ActionMessageResponse.serializer(),
    )

    suspend fun stopTrader(traderId: String): ApiResult<ActionMessageResponse> = executePost(
        base = baseUrl,
        pathSegments = listOf("api", "traders", traderId, "stop"),
        bodyJson = null,
        serializer = ActionMessageResponse.serializer(),
    )

    suspend fun closePosition(
        traderId: String,
        symbol: String,
        side: String,
    ): ApiResult<ActionMessageResponse> {
        val payload = json.encodeToString(
            ClosePositionRequest.serializer(),
            ClosePositionRequest(symbol = symbol, side = side.uppercase()),
        )
        return executePost(
            base = baseUrl,
            pathSegments = listOf("api", "traders", traderId, "close-position"),
            bodyJson = payload,
            serializer = ActionMessageResponse.serializer(),
        )
    }

    private suspend fun <T> executeGet(
        base: String,
        pathSegments: List<String>,
        queryParams: Map<String, String> = emptyMap(),
        serializer: KSerializer<T>,
        requireAuth: Boolean = true,
    ): ApiResult<T> {
        val url = buildUrl(base, pathSegments, queryParams)
        val request = buildRequest(url, requireAuth)
            .get()
            .build()
        return executeAndDecode(request, serializer, requireAuth)
    }

    private suspend fun <T> executePost(
        base: String,
        pathSegments: List<String>,
        bodyJson: String?,
        serializer: KSerializer<T>,
        requireAuth: Boolean = true,
    ): ApiResult<T> {
        val url = buildUrl(base, pathSegments, emptyMap())
        val body: RequestBody = (bodyJson ?: "{}").toRequestBody(JSON_MEDIA_TYPE)
        val request = buildRequest(url, requireAuth)
            .post(body)
            .build()
        return executeAndDecode(request, serializer, requireAuth)
    }

    private fun buildUrl(
        base: String,
        pathSegments: List<String>,
        queryParams: Map<String, String>,
    ): HttpUrl {
        val normalized = normalizeBaseUrl(base)
        if (normalized.isBlank()) {
            throw QoraApiException("请先配置 Qora 服务器地址")
        }
        val parsed = normalized.toHttpUrlOrNull()
            ?: throw QoraApiException("服务器地址格式无效：$normalized")
        val builder = parsed.newBuilder()
        pathSegments.forEach { builder.addPathSegment(it) }
        queryParams.forEach { (key, value) -> builder.addQueryParameter(key, value) }
        return builder.build()
    }

    private fun buildRequest(url: HttpUrl, requireAuth: Boolean): Request.Builder {
        val builder = Request.Builder()
            .url(url)
            .header("Accept", "application/json")
        if (requireAuth) {
            val token = authToken
            if (token.isNullOrBlank()) {
                onUnauthorized?.invoke()
                throw QoraApiException("登录凭证缺失，请重新登录", statusCode = 401)
            }
            builder.header("Authorization", "Bearer $token")
        }
        return builder
    }

    private suspend fun <T> executeAndDecode(
        request: Request,
        serializer: KSerializer<T>,
        notifyOn401: Boolean,
    ): ApiResult<T> {
        val response = awaitCall(client.newCall(request))
        return withContext(Dispatchers.IO) {
            response.use { res ->
                val rawBody = res.body?.string().orEmpty()
                if (!res.isSuccessful) {
                    if (res.code == 401 && notifyOn401) {
                        onUnauthorized?.invoke()
                    }
                    val serverMessage = parseApiErrorBody(rawBody)
                    val fallback = when (res.code) {
                        401 -> "登录已过期或账号密码错误"
                        403 -> "没有权限执行该操作"
                        404 -> "目标资源不存在"
                        else -> "请求失败（HTTP ${res.code}）"
                    }
                    throw QoraApiException(
                        message = serverMessage.ifBlank { fallback },
                        statusCode = res.code,
                    )
                }

                val isStale = res.header("X-NOFX-Stale") == "1"
                val cachedAt = res.header("X-NOFX-Cached-At")?.takeIf { it.isNotBlank() }

                val decoded = try {
                    json.decodeFromString(serializer, rawBody)
                } catch (err: Exception) {
                    throw QoraApiException(
                        message = "数据解析失败：${err.message ?: "响应格式不匹配"}",
                        statusCode = res.code,
                        cause = err,
                    )
                }
                ApiResult(
                    data = decoded,
                    isStale = isStale,
                    cachedAt = cachedAt,
                )
            }
        }
    }

    private suspend fun awaitCall(call: Call): Response = suspendCancellableCoroutine { cont ->
        cont.invokeOnCancellation { call.cancel() }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                if (cont.isCancelled) return
                cont.resumeWithException(
                    QoraApiException(
                        message = "网络请求失败：${e.message ?: "无法连接服务器"}",
                        cause = e,
                    ),
                )
            }

            override fun onResponse(call: Call, response: Response) {
                if (cont.isCancelled) {
                    response.close()
                    return
                }
                cont.resume(response)
            }
        })
    }

    companion object {
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

        fun normalizeBaseUrl(raw: String): String {
            val trimmed = raw.trim()
            if (trimmed.isEmpty()) return ""
            val withScheme = if (trimmed.startsWith("http://", ignoreCase = true) ||
                trimmed.startsWith("https://", ignoreCase = true)
            ) {
                trimmed
            } else {
                val lower = trimmed.lowercase()
                val isLocalLike = lower.startsWith("localhost") ||
                    lower.startsWith("127.") ||
                    lower.startsWith("10.") ||
                    lower.startsWith("192.168.") ||
                    lower.startsWith("172.") ||
                    lower.startsWith("100.") ||
                    lower.contains(".local") ||
                    lower.contains(".lan")
                if (isLocalLike) "http://$trimmed" else "https://$trimmed"
            }
            return withScheme
                .trimEnd('/')
                .removeSuffix("/api")
                .trimEnd('/')
        }

        fun isRawIpv4HttpUrl(raw: String): Boolean {
            val url = normalizeBaseUrl(raw).toHttpUrlOrNull() ?: return false
            if (!url.scheme.equals("http", ignoreCase = true)) return false
            return IPV4_REGEX.matches(url.host) &&
                url.host != "127.0.0.1" &&
                url.host != "10.0.2.2"
        }

        private val IPV4_REGEX = Regex("^\\d{1,3}(\\.\\d{1,3}){3}$")
    }
}
