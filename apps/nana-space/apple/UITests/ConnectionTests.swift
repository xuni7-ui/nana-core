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
        let subject = web.textFields["Subject ID"]
        XCTAssertTrue(subject.waitForExistence(timeout: 20))
        subject.tap()
        subject.typeText("ios-qualification")
        let password = web.secureTextFields["会话口令"]
        password.tap()
        password.typeText("TEST_ONLY_NOT_SECRET_ios_qualification")
        web.buttons["安全连接"].tap()

        let signOut = web.buttons["退出并清除本机视图"]
        XCTAssertTrue(signOut.waitForExistence(timeout: 15))
        app.terminate()
        app.launch()
        XCTAssertTrue(signOut.waitForExistence(timeout: 20))
        XCTAssertFalse(subject.exists)

        web.buttons["打开导航"].tap()
        let runtime = web.buttons["运行与边界"].firstMatch
        XCTAssertTrue(runtime.waitForExistence(timeout: 10))
        runtime.tap()
        let restart = web.buttons["重启并核验同一身份"]
        XCTAssertTrue(restart.waitForExistence(timeout: 10))
        for _ in 0..<3 where !restart.isHittable { web.swipeUp() }
        restart.tap()
        let confirm = app.alerts.buttons["确认"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 10))
        confirm.tap()
        let receipt = web.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS %@ AND label CONTAINS %@", "最近操作", "已完成")
        ).firstMatch
        for _ in 0..<4 where !receipt.waitForExistence(timeout: 3) { web.swipeUp() }
        if !receipt.exists { print(web.debugDescription) }
        XCTAssertTrue(receipt.exists, "The runtime page should expose the completed receipt")
    }
}
