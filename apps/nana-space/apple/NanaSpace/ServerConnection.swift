import Foundation

struct ServerConnection: Codable, Equatable {
    let origin: URL
    let storageID: UUID

    init?(address: String) {
        guard var parts = URLComponents(string: address.trimmingCharacters(in: .whitespacesAndNewlines)),
              parts.scheme?.lowercased() == "https", let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.path.isEmpty || parts.path == "/",
              (1...65535).contains(parts.port ?? 443) else { return nil }
        parts.scheme = "https"
        parts.host = host.lowercased()
        parts.path = ""
        if parts.port == 443 { parts.port = nil }
        guard let url = parts.url else { return nil }
        origin = url
        storageID = UUID()
    }

    var startURL: URL? {
        var parts = URLComponents(url: origin, resolvingAgainstBaseURL: false)
        parts?.path = "/index.html"
        parts?.queryItems = [URLQueryItem(name: "source", value: "live")]
        parts?.fragment = "home"
        return parts?.url
    }

    func allows(_ url: URL) -> Bool {
        url.scheme?.lowercased() == "https" && url.host?.lowercased() == origin.host?.lowercased()
            && (url.port ?? 443) == (origin.port ?? 443) && url.user == nil && url.password == nil
    }
}
