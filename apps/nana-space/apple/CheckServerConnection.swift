import Foundation

@main
struct CheckServerConnection {
    static func main() throws {
        let connection = ServerConnection(address: " https://Space.Example:443/ ")!
        precondition(connection.origin.absoluteString == "https://space.example")
        precondition(connection.startURL?.absoluteString == "https://space.example/index.html?source=live#home")
        precondition(connection.allows(URL(string: "https://space.example:443/api/nana-space/v2/bootstrap")!))
        for address in ["http://space.example", "https://space.example:444", "https://another.example",
                        "https://user@space.example"] {
            precondition(!connection.allows(URL(string: address)!))
        }
        for address in ["http://space.example", "https://space.example/path", "https://space.example?q=1",
                        "https://space.example#home", "https://user@space.example", "https://space.example:65536"] {
            precondition(ServerConnection(address: address) == nil)
        }
        let second = ServerConnection(address: "https://space.example:444")!
        precondition(second.storageID != connection.storageID)
        let encoded = try JSONEncoder().encode(connection)
        let decoded = try JSONDecoder().decode(ServerConnection.self, from: encoded)
        precondition(decoded == connection)
        print("HTTPS origin, partition identity and persistence checks passed")
    }
}
