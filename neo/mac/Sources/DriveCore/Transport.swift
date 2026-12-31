import Foundation

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

public struct Grant: Decodable {
    let url: URL
    let headers: [String: String]

    public func request() throws -> URLRequest {
        guard url.scheme == "wss", url.host?.hasSuffix(".modal.run") == true, url.path == "/v1/drive",
              Set(headers.keys) == Set(["Modal-Key", "Modal-Secret"]), url.user == nil,
              url.password == nil, url.query == nil, url.port == nil else { throw DriveError.offline }
        var request = URLRequest(url: url, timeoutInterval: 30)
        request.allHTTPHeaderFields = headers
        return request
    }
}

/// One ordered writer. If a slow uplink would drop microphone samples, close the session.
@MainActor
public final class Transport {
    private let session: URLSession
    private let socket: URLSessionWebSocketTask
    private let outgoing = AsyncStream<URLSessionWebSocketTask.Message>.makeStream(bufferingPolicy: .bufferingOldest(24))
    private var writer: Task<Void, Never>?

    public init(request: URLRequest) {
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
        socket = session.webSocketTask(with: request)
        socket.maximumMessageSize = Wire.limit
    }

    public func open() {
        socket.resume()
        writer = Task { [outgoing, socket] in
            do {
                for await message in outgoing.stream {
                    try Task.checkCancellation()
                    try await socket.send(message)
                }
            } catch {
                socket.cancel(with: .goingAway, reason: nil)
            }
        }
    }

    public func send(_ message: URLSessionWebSocketTask.Message) throws {
        guard case .enqueued = outgoing.continuation.yield(message) else { throw DriveError.busy }
    }

    public func receive() async throws -> Data {
        guard case let .string(json) = try await socket.receive() else { throw DriveError.protocolError }
        return Data(json.utf8)
    }

    public func close() {
        writer?.cancel()
        outgoing.continuation.finish()
        socket.cancel(with: .goingAway, reason: nil)
        session.invalidateAndCancel()
    }
}
