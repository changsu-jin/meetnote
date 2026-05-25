/**
 * SSO 인증 E2E 테스트 — Scenarios S57~S59 (REC-80, ADR-007).
 *
 * SSO ON 모드(`MEETNOTE_TEST_SSO=1`)에서만 의미 있음. SSO OFF 모드에선 spec 전체 skip.
 *
 * 환경:
 *  - 서버 SSOClient는 mock host 모드 (auth/sso_client.py MOCK_HOST 분기). TEST_SSO_TOKEN을 valid로 응답.
 *  - 플러그인은 connectObsidian 시점에 mock 토큰 자동 주입(injectMockSSOTokenIfNeeded).
 */

import { test, expect } from "@playwright/test";
import {
	connectObsidian,
	openSidePanel,
	waitForPanel,
	clearSSOToken,
	injectMockSSOTokenIfNeeded,
	TEST_SSO_USER_ID,
	type ObsidianInstance,
} from "../helpers/obsidian";

let obsidian: ObsidianInstance;

const SSO_MODE = process.env.MEETNOTE_TEST_SSO === "1";

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
	if (!SSO_MODE) return;
	obsidian = await connectObsidian();
	await openSidePanel(obsidian.window);
	await waitForPanel(obsidian.window);
});

test.afterAll(async () => {
	if (!SSO_MODE) return;
	// 다음 spec을 위해 mock 토큰을 다시 주입한 상태로 정리
	await injectMockSSOTokenIfNeeded(obsidian.window);
});

async function rerenderSidePanel(): Promise<void> {
	await obsidian.window.evaluate(async () => {
		const leaves = (window as any).app.workspace.getLeavesOfType("meetnote-side-panel");
		for (const leaf of leaves) {
			await leaf.view.render();
		}
	});
	await obsidian.window.waitForTimeout(300);
}

// ── S57 ─────────────────────────────────────────────────────────────────
test("S57: SSO ON + 토큰 없음 → 사이드 패널에 '로그인 필요' prompt", async () => {
	test.skip(!SSO_MODE, "SSO OFF 모드에선 의미 없음");

	await clearSSOToken(obsidian.window);
	await rerenderSidePanel();

	const loginPrompt = obsidian.window.locator(".meetnote-login-prompt");
	await expect(loginPrompt).toBeVisible({ timeout: 5000 });
	await expect(loginPrompt.locator(".meetnote-login-title")).toHaveText("로그인이 필요합니다");
	await expect(loginPrompt.locator(".meetnote-login-btn")).toBeVisible();

	// 정상 영역(녹음 목록 등)은 렌더링 안 됨
	await expect(obsidian.window.locator(".meetnote-recording-list")).toHaveCount(0);
});

// ── S58 ─────────────────────────────────────────────────────────────────
test("S58: SSO ON + 토큰 주입됨 → 정상 화면 + 사용자 ID 표시 + 로그아웃 버튼", async () => {
	test.skip(!SSO_MODE, "SSO OFF 모드에선 의미 없음");

	await injectMockSSOTokenIfNeeded(obsidian.window);
	await rerenderSidePanel();

	// 로그인 prompt 사라짐
	await expect(obsidian.window.locator(".meetnote-login-prompt")).toHaveCount(0);

	// 사용자 ID + 로그아웃 버튼 확인
	const ssoRow = obsidian.window.locator(".meetnote-sso-row");
	await expect(ssoRow).toBeVisible({ timeout: 5000 });
	await expect(ssoRow.locator(".meetnote-sso-user")).toHaveText(TEST_SSO_USER_ID);
	await expect(ssoRow.getByRole("button", { name: "로그아웃" })).toBeVisible();
});

// ── S59 ─────────────────────────────────────────────────────────────────
test("S59: 로그아웃 → 토큰 클리어 + 로그인 prompt 복귀", async () => {
	test.skip(!SSO_MODE, "SSO OFF 모드에선 의미 없음");

	// 시작: 로그인된 상태 보장
	await injectMockSSOTokenIfNeeded(obsidian.window);
	await rerenderSidePanel();
	await expect(obsidian.window.locator(".meetnote-sso-row")).toBeVisible({ timeout: 5000 });

	// 로그아웃 버튼 클릭 (Notice 처리 + saveSettings + reconnectBackend)
	await obsidian.window.locator(".meetnote-sso-row button:has-text('로그아웃')").first().click({ force: true });

	// settings.ssoToken 비워질 때까지 polling — fixed timeout 대신 race-free.
	// 직전 spec이 짧으면 isSSOEnabled fetch / saveSettings race로 비움이 늦어질 수 있음.
	await expect.poll(
		async () => await obsidian.window.evaluate(() => {
			const plugin = (window as any).app.plugins.plugins["meetnote"];
			return plugin.settings.ssoToken;
		}),
		{ timeout: 5000, intervals: [100, 200, 400] },
	).toBe("");

	// 로그인 prompt 다시 보임
	await rerenderSidePanel();
	await expect(obsidian.window.locator(".meetnote-login-prompt")).toBeVisible({ timeout: 5000 });
});
