import SwiftUI
import UIKit
import WebKit

struct SpaceWebView: UIViewRepresentable {
    let connection: ServerConnection
    @Binding var failed: Bool

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = WKWebsiteDataStore(forIdentifier: connection.storageID)
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        let webView = WKWebView(frame: .zero, configuration: config)
        webView.allowsBackForwardNavigationGestures = true
        webView.navigationDelegate = context.coordinator
        webView.uiDelegate = context.coordinator
        if let url = connection.startURL { webView.load(URLRequest(url: url)) }
        return webView
    }

    func updateUIView(_ webView: WKWebView, context: Context) {}

    func makeCoordinator() -> Coordinator {
        Coordinator(connection: connection) { failed = $0 }
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        let connection: ServerConnection
        let showFailure: (Bool) -> Void

        init(connection: ServerConnection, showFailure: @escaping (Bool) -> Void) {
            self.connection = connection
            self.showFailure = showFailure
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = action.request.url else {
                decisionHandler(.cancel)
                return
            }
            if connection.allows(url) {
                if action.targetFrame == nil {
                    decisionHandler(.cancel)
                    webView.load(action.request)
                } else {
                    decisionHandler(.allow)
                }
                return
            }
            decisionHandler(.cancel)
            if action.navigationType == .linkActivated && action.targetFrame?.isMainFrame != false &&
                url.scheme?.lowercased() == "https" && url.user == nil && url.password == nil {
                UIApplication.shared.open(url)
            }
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            showFailure(false)
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            if (error as NSError).code != NSURLErrorCancelled { showFailure(true) }
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            if (error as NSError).code != NSURLErrorCancelled { showFailure(true) }
        }

        func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
            guard frame.isMainFrame, let url = frame.request.url, connection.allows(url),
                  var presenter = webView.window?.rootViewController else {
                completionHandler(false)
                return
            }
            while let next = presenter.presentedViewController { presenter = next }
            let alert = UIAlertController(title: connection.origin.host, message: String(message.prefix(500)), preferredStyle: .alert)
            alert.addAction(UIAlertAction(title: "取消", style: .cancel) { _ in completionHandler(false) })
            alert.addAction(UIAlertAction(title: "确认", style: .default) { _ in completionHandler(true) })
            presenter.present(alert, animated: true)
        }
    }
}
