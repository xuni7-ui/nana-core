import XCTest

final class ConnectionTests: XCTestCase {
    func testOriginalBFFSessionReturnsAfterRelaunchAndVerifiesHostOperation() {
        let app = XCUIApplication()
        app.launch()

        let address = app.textFields["服务器 HTTPS 地址"]
        XCTAssertTrue(address.waitForExistence(timeout: 10))
        address.tap()
        address.typeText("https://127.0.0.1:18445")
        app.buttons["连接"].tap()

        let web = app.webViews.firstMatch
        // Query below the application. WebKit's root can have conflicting
        // automation types in its legacy and modern accessibility snapshots.
        let subject = app.textFields["Subject ID"]
        guard subject.waitForExistence(timeout: 35) else {
            print(app.debugDescription)
            return XCTFail("The HTTPS Web login should load")
        }
        subject.tap()
        subject.typeText("ios-qualification")
        let password = app.secureTextFields["会话口令"]
        password.tap()
        password.typeText("TEST_ONLY_NOT_SECRET_ios_qualification")
        app.buttons["安全连接"].tap()

        let signOut = app.buttons["退出并清除本机视图"]
        XCTAssertTrue(signOut.waitForExistence(timeout: 15))
        app.terminate()
        app.launch()
        XCTAssertTrue(signOut.waitForExistence(timeout: 20))
        XCTAssertFalse(subject.exists)

        app.buttons["打开导航"].tap()
        let searchField = app.searchFields["查找功能"]
        let search = searchField.waitForExistence(timeout: 2) ? searchField : app.textFields["查找功能"]
        guard search.waitForExistence(timeout: 10) else { return XCTFail("The navigation drawer should expose search") }
        search.tap()
        search.typeText("runtime")
        let runtime = app.buttons["运行与边界"].firstMatch
        let runtimeReady = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in runtime.isHittable }, object: runtime)
        guard XCTWaiter.wait(for: [runtimeReady], timeout: 10) == .completed else {
            print(app.debugDescription)
            return XCTFail("Runtime should be reachable in the filtered drawer")
        }
        runtime.tap()
        let restart = app.buttons["重启并核验同一身份"]
        XCTAssertTrue(restart.waitForExistence(timeout: 10))
        for _ in 0..<3 where !restart.isHittable { web.swipeUp() }
        restart.tap()
        let confirm = app.alerts.buttons["确认"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 10))
        confirm.tap()
        let receipt = app.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS %@ AND label CONTAINS %@", "最近操作", "已完成")
        ).firstMatch
        for _ in 0..<4 where !receipt.waitForExistence(timeout: 3) { web.swipeUp() }
        if !receipt.exists { print(app.debugDescription) }
        XCTAssertTrue(receipt.exists, "The runtime page should expose the completed receipt")
    }
}
