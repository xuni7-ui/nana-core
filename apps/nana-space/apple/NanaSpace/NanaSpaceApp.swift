import SwiftUI

@main
struct NanaSpaceApp: App {
    var body: some Scene {
        WindowGroup { SpaceView() }
    }
}

private struct SpaceView: View {
    @AppStorage("nana.space.connection.v1") private var storedConnection = Data()
    @State private var editing = false
    @State private var failure = false
    @State private var reload = UUID()

    private var connection: ServerConnection? {
        try? JSONDecoder().decode(ServerConnection.self, from: storedConnection)
    }

    var body: some View {
        NavigationStack {
            Group {
                if let connection {
                    SpaceWebView(connection: connection, failed: $failure)
                        .id(reload)
                        .safeAreaInset(edge: .top) {
                            if failure {
                                HStack {
                                    Text("暂时无法打开服务器")
                                    Spacer()
                                    Button("重试") {
                                        failure = false
                                        reload = UUID()
                                    }
                                }
                                .padding()
                                .background(.regularMaterial)
                            }
                        }
                } else {
                    ConnectionEditor(address: "", save: save)
                }
            }
            .navigationTitle("Nana Space")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if connection != nil {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("服务器") { editing = true }
                    }
                }
            }
            .sheet(isPresented: $editing) {
                ConnectionEditor(address: connection?.origin.absoluteString ?? "", save: save)
            }
        }
    }

    private func save(_ selected: ServerConnection) {
        if selected.origin != connection?.origin,
           let data = try? JSONEncoder().encode(selected) {
            storedConnection = data
            failure = false
            reload = UUID()
        }
        editing = false
    }
}

private struct ConnectionEditor: View {
    @State private var address: String
    @State private var invalid = false
    let save: (ServerConnection) -> Void

    init(address: String, save: @escaping (ServerConnection) -> Void) {
        _address = State(initialValue: address)
        self.save = save
    }

    var body: some View {
        Form {
            Section("连接已有主体") {
                TextField("服务器 HTTPS 地址", text: $address)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                if invalid { Text("请输入完整 HTTPS 地址，只填写域名和可选端口。") }
                Button("连接") {
                    guard let selected = ServerConnection(address: address) else {
                        invalid = true
                        return
                    }
                    save(selected)
                }
                .disabled(address.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
    }
}
