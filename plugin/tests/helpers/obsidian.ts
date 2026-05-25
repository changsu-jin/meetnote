/**
 * Obsidian connection helper for Playwright E2E tests.
 *
 * Strategy: Connect to an already-running Obsidian instance via CDP.
 *
 * Prerequisites:
 * 1. Open Obsidian with test vault
 * 2. Launch Obsidian with remote debugging:
 *    /Applications/Obsidian.app/Contents/MacOS/Obsidian --remote-debugging-port=9222
 *    Or set OBSIDIAN_CDP_URL env var
 */

import { chromium, type Browser, type Page } from "@playwright/test";

const CDP_URL = process.env.OBSIDIAN_CDP_URL || "http://localhost:9222";

export interface ObsidianInstance {
	browser: Browser;
	window: Page;
}

export async function connectObsidian(): Promise<ObsidianInstance> {
	const browser = await chromium.connectOverCDP(CDP_URL);
	const contexts = browser.contexts();
	if (contexts.length === 0) {
		throw new Error("No browser contexts found. Is Obsidian running with --remote-debugging-port=9222?");
	}

	const pages = contexts[0].pages();
	if (pages.length === 0) {
		throw new Error("No pages found in Obsidian.");
	}

	// Find the main Obsidian window (has .workspace)
	let window: Page | null = null;
	for (const page of pages) {
		const hasWorkspace = await page.$(".workspace");
		if (hasWorkspace) {
			window = page;
			break;
		}
	}

	if (!window) {
		window = pages[0];
	}

	// Vault 이름 가드 — 혹시라도 엉뚱한 vault(운영 등)에 연결되면 즉시 abort.
	// run-tests.sh는 --user-data-dir로 운영 Obsidian과 구조적 격리를 하지만,
	// user-data-dir seed가 깨졌거나 수동으로 Obsidian이 다른 vault를 열었을 때의
	// 이중 안전장치. 환경변수 TEST_VAULT_NAME으로 기대 vault 이름 지정 (기본 "test").
	const expected = process.env.TEST_VAULT_NAME || "test";
	const actual = await window.evaluate(() => {
		try {
			return (window as any).app?.vault?.getName?.() ?? null;
		} catch {
			return null;
		}
	});
	if (actual !== expected) {
		await browser.close().catch(() => {});
		throw new Error(
			`❌ 잘못된 vault에 연결되었습니다: '${actual}' (기대: '${expected}'). ` +
			`운영 vault 오염 방지를 위해 abort합니다. ` +
			`run-tests.sh가 --user-data-dir=~/.meetnote-test-obsidian로 실행되는지 확인하세요.`
		);
	}

	// SSO ON 모드면 모든 spec 시작 전에 자동으로 mock 토큰 주입.
	// (SSO OFF 모드에선 no-op — 회귀 영향 없음)
	await injectMockSSOTokenIfNeeded(window);

	return { browser, window };
}

export async function openSidePanel(window: Page): Promise<void> {
	// 키보드/IME 의존 제거 — command API 직접 호출.
	// (한국어 IME composition으로 character가 두 번 입력되는 케이스에서 팔레트가
	// 안 닫히고 사이드 패널 위를 덮어 후속 spec의 클릭/렌더를 차단하던 문제)
	// 잔존 팔레트가 떠 있으면 Escape으로 정리한 뒤 명령어 실행.
	await window.keyboard.press("Escape").catch(() => {});
	await window.waitForTimeout(150);
	await window.evaluate(() => {
		(window as any).app.commands.executeCommandById("meetnote:open-side-panel");
	});
	await window.waitForTimeout(800);
}

export async function waitForPanel(window: Page): Promise<void> {
	await window.waitForSelector(".meetnote-side-panel", { timeout: 10000 });
}

/**
 * SSO ON 모드(`MEETNOTE_TEST_SSO=1`)일 때 테스트용 가짜 SSO 토큰을 plugin
 * settings에 사전 주입한다. 실제 PurpleAuth 로그인을 우회해 인증된 상태로
 * 테스트 시나리오를 진행할 수 있게 한다.
 *
 * 짝꿍: backend의 mock SSOClient(이 토큰을 항상 valid로 응답).
 *
 * SSO OFF 모드(default)에선 no-op.
 */
export const TEST_SSO_TOKEN = "test-mock-sso-token-fixed";
export const TEST_SSO_USER_ID = "cs.jin@purple.io";

/**
 * SSO ON 모드일 때 테스트가 server에 직접 fetch 할 때 사용할 인증 헤더.
 * SSO OFF 모드에선 빈 객체 — 회귀 영향 없음.
 *
 * 사용 예:
 *   await fetch(`${baseUrl}/api`, { headers: { ...getTestAuthHeaders(), 'Content-Type': 'application/json' } })
 */
export function getTestAuthHeaders(): Record<string, string> {
	if (process.env.MEETNOTE_TEST_SSO !== "1") return {};
	return { Authorization: `Bearer ${TEST_SSO_TOKEN}` };
}

export async function injectMockSSOTokenIfNeeded(window: Page): Promise<void> {
	if (process.env.MEETNOTE_TEST_SSO !== "1") return;
	await window.evaluate(
		async ({ token, userId }) => {
			const plugin = (window as any).app.plugins.plugins["meetnote"];
			if (!plugin) return;
			plugin.settings.ssoToken = token;
			plugin.settings.ssoUserId = userId;
			await plugin.saveSettings();
			// backend client에도 토큰 반영해 WebSocket 재연결 시 사용
			if (typeof plugin.reconnectBackend === "function") {
				plugin.reconnectBackend();
			}
		},
		{ token: TEST_SSO_TOKEN, userId: TEST_SSO_USER_ID },
	);
}

/** 테스트 중 SSO 토큰 강제 클리어 — "로그인 필요" prompt 시나리오 검증용 */
export async function clearSSOToken(window: Page): Promise<void> {
	await window.evaluate(async () => {
		const plugin = (window as any).app.plugins.plugins["meetnote"];
		if (!plugin) return;
		plugin.settings.ssoToken = "";
		plugin.settings.ssoUserId = "";
		await plugin.saveSettings();
		if (typeof plugin.reconnectBackend === "function") {
			plugin.reconnectBackend();
		}
	});
}

/**
 * Clean up test-generated files in the vault.
 * Removes files matching test patterns (temp rename files, test recordings).
 */
export async function cleanupTestData(window: Page): Promise<number> {
	const deleted = await window.evaluate(async () => {
		const app = (window as any).app;
		let count = 0;
		const files = app.vault.getFiles();
		for (const file of files) {
			if (
				file.path.startsWith("_test_") ||
				file.path.includes("_test_rename") ||
				file.path.includes("_test_renamed")
			) {
				await app.vault.delete(file);
				count++;
			}
		}
		return count;
	});
	return deleted;
}
