import XCTest
@testable import QoraCore

final class MockURLProtocol: URLProtocol {
    static var handler: ((URLRequest) throws -> (HTTPURLResponse, Data))?

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let handler = Self.handler else {
            client?.urlProtocol(self, didFailWithError: URLError(.badServerResponse))
            return
        }
        do {
            let (resp, data) = try handler(request)
            client?.urlProtocol(self, didReceive: resp, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        } catch {
            client?.urlProtocol(self, didFailWithError: error)
        }
    }

    override func stopLoading() {}
}

final class QoraCoreTests: XCTestCase {
    private func makeSession() -> URLSession {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.protocolClasses = [MockURLProtocol.self]
        return URLSession(configuration: cfg)
    }

    func testURLNormalizer() {
        XCTAssertEqual(QoraURLNormalizer.normalize("192.168.1.20:8080")?.absoluteString, "http://192.168.1.20:8080")
        XCTAssertEqual(QoraURLNormalizer.normalize("https://qora.tailnet.ts.net/api/")?.absoluteString, "https://qora.tailnet.ts.net")
        XCTAssertEqual(QoraURLNormalizer.normalize("  http://10.0.0.5:18080///  ")?.absoluteString, "http://10.0.0.5:18080")
        XCTAssertNil(QoraURLNormalizer.normalize(""))
        XCTAssertNil(QoraURLNormalizer.normalize("ftp://example.com"))
    }

    func testFormatters() {
        XCTAssertEqual(QoraFormatters.signedUSD(1234.56), "+1,234.56")
        XCTAssertEqual(QoraFormatters.signedUSD(-42.1), "−42.10")
        XCTAssertEqual(QoraFormatters.signedPct(3.456), "+3.46%")
        XCTAssertEqual(QoraFormatters.shortSymbol("BTCUSDT"), "BTC")
        XCTAssertEqual(QoraFormatters.shortSymbol("NVDAUSDC"), "NVDA")
    }

    func testFetchPositionsCoalescesNullAndParsesStaleHeader() async throws {
        let client = QoraAPIClient(
            baseURL: URL(string: "http://127.0.0.1:8080"),
            token: "test-jwt",
            session: makeSession()
        )
        MockURLProtocol.handler = { req in
            XCTAssertEqual(req.value(forHTTPHeaderField: "Authorization"), "Bearer test-jwt")
            let resp = HTTPURLResponse(
                url: req.url!,
                statusCode: 200,
                httpVersion: nil,
                headerFields: [
                    "X-NOFX-Stale": "1",
                    "X-NOFX-Cached-At": "2026-12-20T01:00:00Z"
                ]
            )!
            return (resp, Data("null".utf8))
        }

        let res = try await client.fetchPositions(traderId: "t1")
        XCTAssertEqual(res.value, [])
        XCTAssertTrue(res.isStale)
        XCTAssertNotNil(res.cachedAt)
    }

    func testDecodePositionHistoryWithNullableStatsAndPartialCloseError() throws {
        let raw = """
        {
          "positions": [],
          "partial_closes": null,
          "stats": null,
          "symbol_stats": null,
          "direction_stats": null,
          "partial_closes_error": "db locked"
        }
        """
        let decoded = try QoraDateParser.makeJSONDecoder().decode(PositionHistoryResponse.self, from: Data(raw.utf8))
        XCTAssertTrue(decoded.positions.isEmpty)
        XCTAssertTrue(decoded.partialCloses.isEmpty)
        XCTAssertNil(decoded.stats)
        XCTAssertEqual(decoded.partialClosesError, "db locked")
    }

    func testDecodeRiskStatusWithFractionalTimestampAndFactorQuant() throws {
        let raw = """
        {
          "generated_at": "2026-12-20T01:30:45.123456Z",
          "equity": 502.35,
          "daily_loss_pct": 0.4,
          "daily_loss_cap_pct": 7.0,
          "daily_halted": false,
          "account_drawdown_pct": 3.2,
          "account_drawdown_cap_pct": 25.0,
          "account_breaker_active": false,
          "reduce_only": false,
          "loss_streak_bans": [],
          "positions": [],
          "factor_quant": {
            "tick_interval_sec": 300,
            "targets_as_of": "2026-12-19",
            "targets_status": "ok",
            "targets_rule": "mom_ls_invvol_v1",
            "horizon": 28,
            "drawdown_scale": 1.0
          }
        }
        """
        let risk = try QoraDateParser.makeJSONDecoder().decode(RiskStatus.self, from: Data(raw.utf8))
        XCTAssertNotNil(risk.generatedAt)
        XCTAssertEqual(risk.factorQuant?.targetsRule, "mom_ls_invvol_v1")
        XCTAssertEqual(risk.factorQuant?.horizon, 28)
    }

    func testClosePositionSendsBodyAndDecodesResponse() async throws {
        let client = QoraAPIClient(
            baseURL: URL(string: "http://127.0.0.1:8080"),
            token: "jwt-1",
            session: makeSession()
        )
        MockURLProtocol.handler = { req in
            XCTAssertEqual(req.httpMethod, "POST")
            XCTAssertEqual(req.url?.path, "/api/traders/abc%201/close-position")
            let resp = HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            let json = #"{"message":"Position closed successfully","symbol":"BTCUSDT","side":"LONG","result":{}}"#
            return (resp, Data(json.utf8))
        }
        let res = try await client.closePosition(traderId: "abc 1", symbol: "BTCUSDT", side: "long")
        XCTAssertEqual(res.symbol, "BTCUSDT")
        XCTAssertEqual(res.side, "LONG")
    }

    func testUnauthorizedTriggersCallback() async {
        let exp = expectation(description: "401 callback")
        let client = QoraAPIClient(
            baseURL: URL(string: "http://127.0.0.1:8080"),
            token: "expired",
            session: makeSession(),
            onUnauthorized: { exp.fulfill() }
        )
        MockURLProtocol.handler = { req in
            let resp = HTTPURLResponse(url: req.url!, statusCode: 401, httpVersion: nil, headerFields: nil)!
            return (resp, Data(#"{"error":"token expired"}"#.utf8))
        }
        do {
            _ = try await client.fetchMyTraders()
            XCTFail("Expected unauthorized error")
        } catch let err as QoraAPIError {
            XCTAssertEqual(err, .unauthorized("token expired"))
        } catch {
            XCTFail("Unexpected error: \(error)")
        }
        await fulfillment(of: [exp], timeout: 1.0)
    }

    func testDecodeJSONValueAndCodeReviews() throws {
        let raw = """
        {
          "version": 1,
          "updated_at": "2026-12-20",
          "repo_url": "https://github.com/lemondy/nofx",
          "reviews": [
            {
              "id": "2026-12-19-system-deep-review",
              "date": "2026-12-19",
              "title": "全栈系统深度审查",
              "title_en": "Full-stack review",
              "kind": "fullstack",
              "scope": ["Go", "Python"],
              "baseline_commit": "c2093f1a",
              "summary": "ok",
              "findings": {"total": 48, "high": 24, "medium": 14, "low": 10, "info": 0, "scheme": "P0-P3"},
              "resolution": {"status": "partial", "fixed": 30, "rejected": 0, "open": 18}
            }
          ]
        }
        """
        let manifest = try QoraDateParser.makeJSONDecoder().decode(CodeReviewManifest.self, from: Data(raw.utf8))
        XCTAssertEqual(manifest.reviews.count, 1)
        XCTAssertEqual(manifest.reviews[0].resolution?.fixed, 30)
    }
}
