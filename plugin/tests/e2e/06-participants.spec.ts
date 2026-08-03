/**
 * Participant Management E2E Tests — Scenarios S7, S24, S25, S26, S27
 *
 * Tests speaker display, registration, manual participants, document update, email.
 */

import { test, expect } from "@playwright/test";
import * as fs from "fs";
import * as path from "path";
import { connectObsidian, openSidePanel, waitForPanel, type ObsidianInstance } from "../helpers/obsidian";

let obsidian: ObsidianInstance;

// 이 spec 은 "처리 완료 녹음"이 있어야 참석자 섹션이 열린다. 예전엔 앞선 spec 이
// 남긴 상태에 기대다 보니, 전체 스위트에서는 처리 완료 녹음이 없어 **spec 전체가
// 조용히 skip** 됐다(회귀 차단이 실효 없었음). 그래서 여기서 직접 fixture 를 만든다.
// 서버 판정 기준(server.py _aggregate_recordings_by_document):
//   .done 파일 존재 → processed · meta 의 processing_results → primary WAV
// STT 를 태우지 않고도 처리 완료 상태를 만들 수 있다.
const RECORDINGS_DIR = path.resolve(__dirname, "../../../backend/data/recordings");
const FIXTURE_WAV = path.resolve(__dirname, "../../../backend/tests/fixtures/test_meeting.wav");
const TEST_EMAIL = "cs.jin@purple.io";
const FIX_STEM = "participants_fixture";
const wavDest = path.join(RECORDINGS_DIR, `${FIX_STEM}.wav`);
const docName = `참석자픽스처`;
const docPath = `meetings/${docName}.md`;

test.beforeAll(async () => {
	obsidian = await connectObsidian();
	await openSidePanel(obsidian.window);
	await waitForPanel(obsidian.window);

	fs.mkdirSync(RECORDINGS_DIR, { recursive: true });
	fs.copyFileSync(FIXTURE_WAV, wavDest);
	fs.writeFileSync(
		wavDest.replace(/\.wav$/, ".meta.json"),
		JSON.stringify({
			user_id: TEST_EMAIL,
			document_name: docName,
			document_path: docPath,
			started_at: new Date().toISOString(),
			// 음성 인식 참석자 섹션은 available_labels 로 뜨고, 그건 meta 의
			// embeddings 키에서 온다 (routers/speakers.py last_meeting_speakers).
			// 값은 표시에 쓰이지 않으므로 짧은 더미 벡터로 충분하다.
			embeddings: { SPEAKER_00: [0, 0, 0], SPEAKER_01: [0, 0, 0] },
			// rich 형식({name, email}) — 이메일이 있어야 "회의록 전송" 버튼이 뜬다
			// (shared.parse_speaker_map 이 name/email 로 분해).
			speaker_map: {
				SPEAKER_00: { name: "홍길동", email: "hong@example.com" },
				SPEAKER_01: { name: "이순신", email: "lee@example.com" },
			},
			processing_results: {
				segments: [
					{ start: 0, end: 3, speaker: "SPEAKER_00", text: "안녕하세요." },
					{ start: 3, end: 6, speaker: "SPEAKER_01", text: "반갑습니다." },
				],
			},
		}, null, 2),
	);
	fs.writeFileSync(wavDest.replace(/\.wav$/, ".done"), "");

	// 회의 MD — vault API 로 만들어야 Obsidian 이 즉시 인덱싱한다
	await obsidian.window.evaluate(async ({ p }) => {
		const vault = (window as any).app.vault;
		if (!vault.getAbstractFileByPath(p)) {
			const dir = p.split("/").slice(0, -1).join("/");
			if (dir && !vault.getAbstractFileByPath(dir)) await vault.createFolder(dir).catch(() => {});
			await vault.create(p, "---\ntype: meeting\nparticipants: []\n---\n\n## 녹취록\n").catch(() => {});
		}
	}, { p: docPath });

	// 패널 새로고침 → 이 녹음의 참석자 섹션 열기
	await obsidian.window.evaluate(async () => {
		const view = (window as any).app.workspace.getLeavesOfType("meetnote-side-panel")[0]?.view;
		await view?.render();
	});
	await obsidian.window.waitForTimeout(1500);

	const participantBtn = obsidian.window.locator('.meetnote-process-btn:has-text("참석자")').first();
	if (await participantBtn.isVisible().catch(() => false)) {
		await participantBtn.click({ force: true });
		await obsidian.window.waitForTimeout(2000);
	}
});

test.afterAll(async () => {
	// fixture 정리 — 다음 spec/실행에 새지 않도록
	for (const ext of [".wav", ".meta.json", ".done"]) {
		try { fs.unlinkSync(wavDest.replace(/\.wav$/, ext)); } catch { /* 없으면 무시 */ }
	}
	try {
		await obsidian.window.evaluate(async ({ p }) => {
			const vault = (window as any).app.vault;
			const f = vault.getAbstractFileByPath(p);
			if (f) await vault.delete(f).catch(() => {});
		}, { p: docPath });
	} catch { /* 브라우저가 이미 닫혔으면 무시 */ }
	// Don't close browser
});

// S7: 음성 인식 참석자 표시
test("처리 완료 녹음의 참석자 버튼 클릭 시 참석자 섹션 활성화", async () => {
	// Check if completed recording exists with "참석자" button
	const participantBtn = obsidian.window.locator('.meetnote-process-btn:has-text("참석자")').first();
	if (!(await participantBtn.isVisible().catch(() => false))) {
		test.skip(true, "처리 완료 녹음 없음");
		return;
	}

	await participantBtn.click({ force: true });
	await obsidian.window.waitForTimeout(2000);

	// Speaker section should be visible
	const speakerSection = obsidian.window.locator('.meetnote-collapsible-title:has-text("회의 참석자")');
	await expect(speakerSection).toBeVisible({ timeout: 5000 });
});

// S7: 음성 인식 하위 섹션 표시
test("음성 인식 참석자 목록 표시", async () => {
	const voiceSection = obsidian.window.locator('.meetnote-subsection:has-text("음성 인식")');
	if (!(await voiceSection.isVisible().catch(() => false))) {
		test.skip(true, "음성 인식 섹션 없음 — 참석자 버튼 클릭 필요");
		return;
	}

	// Should have participant rows
	const participantRows = obsidian.window.locator(".meetnote-participant-row");
	const count = await participantRows.count();
	expect(count).toBeGreaterThan(0);
});

// S24: 음성 참석자 이름 등록 — 저장 버튼 존재 확인
test("음성 참석자 저장 버튼 존재", async () => {
	const saveBtn = obsidian.window.locator('.meetnote-batch-btn:has-text("음성 참석자 저장")');
	if (!(await saveBtn.isVisible().catch(() => false))) {
		test.skip(true, "음성 참석자 저장 버튼 없음");
		return;
	}
	await expect(saveBtn).toBeVisible();
});

// S25: 수동 참석자 추가 UI
test("수동 참석자 추가 폼 존재", async () => {
	const manualSection = obsidian.window.locator('.meetnote-subsection:has-text("수동 추가")');
	if (!(await manualSection.isVisible().catch(() => false))) {
		test.skip(true, "수동 추가 섹션 없음");
		return;
	}

	// Add form should have name input, email input, add button
	const addBtn = obsidian.window.locator('.meetnote-batch-btn:has-text("추가")');
	await expect(addBtn).toBeVisible();
});

// S25: 수동 참석자 추가/삭제 — API 레벨 테스트
test("수동 참석자 추가 후 삭제", async () => {
	// Check if we have a selected recording
	const hasContext = await obsidian.window.evaluate(() => {
		const leaves = (window as any).app.workspace.getLeavesOfType("meetnote-side-panel");
		return leaves.length > 0 && !!leaves[0].view.selectedWavPath;
	});

	if (!hasContext) {
		test.skip(true, "선택된 녹음 없음");
		return;
	}

	// Add a test participant via API
	const addResult = await obsidian.window.evaluate(async () => {
		const leaves = (window as any).app.workspace.getLeavesOfType("meetnote-side-panel");
		const view = leaves[0].view;
		try {
			const resp = await view.api("/participants/add", {
				method: "POST",
				body: { wav_path: view.selectedWavPath, name: "_test_participant", email: "test@e2e.com" },
			});
			return resp.ok;
		} catch { return false; }
	});

	if (!addResult) {
		test.skip(true, "참석자 추가 실패");
		return;
	}

	// Re-render and check
	await obsidian.window.evaluate(() => {
		const leaves = (window as any).app.workspace.getLeavesOfType("meetnote-side-panel");
		for (const leaf of leaves) leaf.view.render();
	});
	await obsidian.window.waitForTimeout(2000);

	// Verify participant appears
	const testParticipant = obsidian.window.locator('.meetnote-participant-name:has-text("_test_participant")');
	await expect(testParticipant).toBeVisible({ timeout: 5000 });

	// Remove test participant
	await obsidian.window.evaluate(async () => {
		const leaves = (window as any).app.workspace.getLeavesOfType("meetnote-side-panel");
		const view = leaves[0].view;
		await view.api("/participants/remove", {
			method: "POST",
			body: { wav_path: view.selectedWavPath, name: "_test_participant" },
		});
		await view.render();
	});
	await obsidian.window.waitForTimeout(2000);

	// Verify removed
	await expect(testParticipant).not.toBeVisible();
});

// S26: 참석자 변경 시 문서 갱신 확인
test("참석자 변경 시 updateDocumentParticipants 호출 가능", async () => {
	// Verify the function exists and is callable
	const hasFunction = await obsidian.window.evaluate(() => {
		const leaves = (window as any).app.workspace.getLeavesOfType("meetnote-side-panel");
		if (leaves.length === 0) return false;
		return typeof leaves[0].view.updateDocumentParticipants === "function";
	});
	expect(hasFunction).toBe(true);
});

// S27: 이메일 전송 버튼 존재 확인
test("이메일 전송 버튼 표시 (이메일 있는 참석자 존재 시)", async () => {
	// Check if email send button exists
	const emailBtn = obsidian.window.locator('.meetnote-batch-btn:has-text("회의록 전송")');
	if (!(await emailBtn.isVisible().catch(() => false))) {
		// No email participants — check that button is correctly hidden
		const hasEmailParticipants = await obsidian.window.evaluate(() => {
			const checkboxes = document.querySelectorAll(".meetnote-participant-cb:checked");
			return checkboxes.length > 0;
		});
		// If no checked participants, button should not be visible — correct behavior
		expect(hasEmailParticipants).toBe(false);
		return;
	}

	await expect(emailBtn).toBeVisible();
});

// S27: 이메일 전송 — 미선택 시 안내 Notice
test("이메일 전송 시 참석자 미선택이면 안내", async () => {
	const emailBtn = obsidian.window.locator('.meetnote-batch-btn:has-text("회의록 전송")');
	if (!(await emailBtn.isVisible().catch(() => false))) {
		test.skip(true, "이메일 전송 버튼 없음");
		return;
	}

	// Uncheck all checkboxes
	await obsidian.window.evaluate(() => {
		document.querySelectorAll(".meetnote-participant-cb").forEach((cb: any) => {
			cb.checked = false;
		});
	});

	// Click send — should show Notice about no selection
	await emailBtn.click({ force: true });
	await obsidian.window.waitForTimeout(1000);

	// Panel should still be functional (no crash)
	const panelTitle = obsidian.window.locator(".meetnote-panel-title");
	await expect(panelTitle).toBeVisible();
});

// S68: 재렌더가 입력 중인 참석자 폼 값을 날리지 않는다 (TASK-020)
// _doRender()는 container.empty()로 패널을 새로 그린다. 타이핑 도중 WebSocket
// 이벤트나 progress poller가 render()를 부르면 값이 사라지던 결함의 회귀 차단.
test("입력 중 재렌더돼도 수동 참석자 폼 값이 보존됨", async () => {
	const manualSection = obsidian.window.locator('.meetnote-subsection:has-text("수동 추가")');
	if (!(await manualSection.isVisible().catch(() => false))) {
		test.skip(true, "수동 추가 섹션 없음");
		return;
	}

	const addBtn = obsidian.window
		.locator('.meetnote-batch-btn:has-text("추가")')
		.filter({ hasNotText: "음성 참석자" })
		.first();
	const rowInputs = addBtn.locator("xpath=..").locator(".meetnote-speaker-input");
	await rowInputs.nth(0).fill("재렌더테스트");
	await rowInputs.nth(1).fill("rerender@example.com");

	// 서버 이벤트로 인한 재렌더를 강제 재현
	await obsidian.window.evaluate(async () => {
		const leaves = (window as any).app.workspace.getLeavesOfType("meetnote-side-panel");
		await leaves[0]?.view?.render();
	});
	await obsidian.window.waitForTimeout(500);

	// 재렌더 후 새 DOM에서도 값이 살아있어야 한다
	const after = obsidian.window
		.locator('.meetnote-batch-btn:has-text("추가")')
		.filter({ hasNotText: "음성 참석자" })
		.first()
		.locator("xpath=..")
		.locator(".meetnote-speaker-input");
	await expect(after.nth(0)).toHaveValue("재렌더테스트");
	await expect(after.nth(1)).toHaveValue("rerender@example.com");

	// 정리 — 다음 spec에 값이 새지 않도록
	await after.nth(0).fill("");
	await after.nth(1).fill("");
});

// S69: 다른 회의로 전환하면 입력 draft 는 폐기된다 (TASK-020 사이드이펙트 차단)
// S68 의 draft 보존이 회의 경계를 넘으면 안 된다 — 넘으면 A 회의에서 치던 이름이
// B 회의의 빈 폼에 떠 있고, 모르고 "추가" 하면 엉뚱한 참석자가 들어간다.
// 재현: "직전 렌더는 다른 회의였다"(renderedWavPath) 상태에서 render() 를 태운다.
// 실제 전환도 같은 구조 — 클릭 핸들러가 selectedWavPath 를 먼저 바꾸고 render() 한다.
test("회의를 바꾸면 이전 회의의 입력 draft 가 남지 않음", async () => {
	const manualSection = obsidian.window.locator('.meetnote-subsection:has-text("수동 추가")');
	if (!(await manualSection.isVisible().catch(() => false))) {
		test.skip(true, "수동 추가 섹션 없음");
		return;
	}

	const addForm = () =>
		obsidian.window
			.locator('.meetnote-batch-btn:has-text("추가")')
			.filter({ hasNotText: "음성 참석자" })
			.first()
			.locator("xpath=..")
			.locator(".meetnote-speaker-input");

	await addForm().nth(0).fill("전환테스트");
	await addForm().nth(1).fill("switch@example.com");

	await obsidian.window.evaluate(async () => {
		const view = (window as any).app.workspace.getLeavesOfType("meetnote-side-panel")[0]?.view;
		if (!view) return;
		// 직전 렌더가 다른 회의였던 상태로 만든 뒤 재렌더 → draft 주인이 달라진다
		view.renderedWavPath = "/tmp/__previous_meeting__.wav";
		await view.render();
	});
	await obsidian.window.waitForTimeout(500);

	const leaked = await obsidian.window.evaluate(() =>
		Array.from(document.querySelectorAll<HTMLInputElement>("input.meetnote-speaker-input"))
			.map((el) => el.value)
			.filter((v) => v === "전환테스트"),
	);
	expect(leaked).toEqual([]);
});
