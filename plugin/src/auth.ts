/**
 * SSO authentication module.
 *
 * Handles the OAuth 2.0 Authorization Code flow:
 * 1. Request login URL from server
 * 2. Open system browser for SSO login
 * 3. Poll server for session token
 * 4. Store token for subsequent requests
 */

import { Notice } from "obsidian";
import type MeetNotePlugin from "./main";

const POLL_INTERVAL_MS = 1000;
const POLL_TIMEOUT_MS = 120000; // 2 minutes

export class SSOAuth {
	private plugin: MeetNotePlugin;
	// 서버 SSO 활성 여부는 런타임 동안 변하지 않으므로 한 번만 fetch 후 캐싱.
	// (사이드 패널이 매 render마다 호출하던 패턴이 누적 race를 만들어 ADR-007 도입.)
	// 서버 재시작/모드 전환 시에는 invalidateSSOCache()로 명시 무효화.
	private ssoEnabledCache: boolean | null = null;
	private ssoEnabledInflight: Promise<boolean> | null = null;

	constructor(plugin: MeetNotePlugin) {
		this.plugin = plugin;
	}

	/** Check if the server has SSO enabled. Result cached after first successful response. */
	async isSSOEnabled(): Promise<boolean> {
		if (this.ssoEnabledCache !== null) return this.ssoEnabledCache;
		if (this.ssoEnabledInflight) return this.ssoEnabledInflight;

		this.ssoEnabledInflight = (async () => {
			try {
				const baseUrl = this.getHttpBaseUrl();
				// /auth/status 는 단독 모드에서도 200 을 준다 (콘솔에 에러로 안 찍힘).
				// 구버전 서버엔 없으므로(404) /auth/login-url 501 판별로 폴백.
				const statusResp = await fetch(`${baseUrl}/auth/status`);
				let enabled: boolean;
				if (statusResp.ok) {
					const data = await statusResp.json();
					enabled = data?.sso_enabled === true;
				} else {
					const resp = await fetch(`${baseUrl}/auth/login-url`);
					enabled = resp.status === 501 ? false : resp.ok;
				}
				this.ssoEnabledCache = enabled;
				return enabled;
			} catch {
				// 네트워크 실패는 캐시하지 않음 — 서버 재기동 후 다시 시도 가능
				return false;
			} finally {
				this.ssoEnabledInflight = null;
			}
		})();
		return this.ssoEnabledInflight;
	}

	/** Invalidate cached SSO status (e.g., after server restart or env change) */
	invalidateSSOCache(): void {
		this.ssoEnabledCache = null;
		this.ssoEnabledInflight = null;
	}

	/** Get the current stored token */
	getToken(): string {
		return this.plugin.settings.ssoToken || "";
	}

	/** Check if we have a valid token */
	hasToken(): boolean {
		return !!this.plugin.settings.ssoToken;
	}

	/** Start the SSO login flow */
	async login(): Promise<boolean> {
		const baseUrl = this.getHttpBaseUrl();

		// Step 1: Get login URL from server
		let loginData: { ok: boolean; url: string; state: string };
		try {
			const resp = await fetch(`${baseUrl}/auth/login-url`);
			loginData = await resp.json();
			if (!loginData.ok) {
				new Notice("SSO login URL 가져오기 실패");
				return false;
			}
		} catch {
			new Notice("서버에 연결할 수 없습니다");
			return false;
		}

		// Step 2: Open system browser
		window.open(loginData.url);

		// Step 3: Poll for token
		const token = await this.pollForToken(baseUrl, loginData.state);
		if (!token) {
			new Notice("로그인 시간 초과. 다시 시도해주세요.");
			return false;
		}

		// Step 4: Store token
		this.plugin.settings.ssoToken = token.token;
		this.plugin.settings.ssoUserId = token.userId;
		await this.plugin.saveSettings();

		// Reconnect backend with new token + refresh side panel
		this.plugin.reconnectBackend();

		new Notice(`로그인 완료: ${token.userId}`);
		return true;
	}

	/** Logout — clear token and notify server */
	async logout(): Promise<void> {
		const token = this.getToken();
		if (token) {
			try {
				const baseUrl = this.getHttpBaseUrl();
				await fetch(`${baseUrl}/auth/logout`, {
					method: "POST",
					headers: { Authorization: `Bearer ${token}` },
				});
			} catch {
				// Server might be down, that's ok
			}
		}

		this.plugin.settings.ssoToken = "";
		this.plugin.settings.ssoUserId = "";
		await this.plugin.saveSettings();
		this.plugin.reconnectBackend();
		new Notice("로그아웃되었습니다.");
	}

	/** Poll the server for the session token after browser login */
	private async pollForToken(
		baseUrl: string,
		state: string,
	): Promise<{ token: string; userId: string } | null> {
		const deadline = Date.now() + POLL_TIMEOUT_MS;

		while (Date.now() < deadline) {
			try {
				const resp = await fetch(`${baseUrl}/auth/token?state=${state}`);
				if (resp.status === 202) {
					// Still waiting for login
					await sleep(POLL_INTERVAL_MS);
					continue;
				}
				if (resp.ok) {
					const data = await resp.json();
					if (data.ok) {
						return { token: data.token, userId: data.user_id };
					}
				}
				// 404 or other error — state expired
				return null;
			} catch {
				await sleep(POLL_INTERVAL_MS);
			}
		}
		return null;
	}

	private getHttpBaseUrl(): string {
		const wsUrl = this.plugin.settings.serverUrl;
		return wsUrl
			.replace(/^ws:/, "http:")
			.replace(/^wss:/, "https:")
			.replace(/\/ws\/?$/, "");
	}
}

function sleep(ms: number): Promise<void> {
	return new Promise((resolve) => setTimeout(resolve, ms));
}
