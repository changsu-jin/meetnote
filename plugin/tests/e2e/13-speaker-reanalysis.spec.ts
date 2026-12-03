import { expect, test } from "@playwright/test";
import { connectObsidian, openSidePanel } from "../helpers/obsidian";

const documentPath = "_test_speaker_preview.md";
const original = [
	"# 테스트 회의",
	"",
	"## 회의 녹취록",
	"> 참석자: 수동 등록 이름",
	"",
	"## 녹취록",
	"### 00:00:01",
	"**화자1**: 줄 안의 화자1 표기와 고친 문장을 그대로 둡니다.",
	"",
	"### 00:00:04 ~ 00:00:05",
	"**직접 지정한 이름**: 수동으로 수정한 발언입니다.",
	"이어지는 문장입니다.",
	"",
	"## 개인 메모",
	"**화자1**: 회의록 밖 표기입니다.",
].join("\n");

test("최근 회의에서 인원 지정, 실패·취소, 미리보기와 화자 표기 적용", async ({}, testInfo) => {
	const { window } = await connectObsidian();
	const recordings = {
		recordings: [{
			filename: "fixture.wav", path: "/test/fixture.wav", processed: true, document_path: documentPath,
			document_name: "화자 재분석 테스트", created: 1710000000, duration_minutes: 1,
		}],
	};
	const allRoute = "**/recordings/all**";
	const previewRoute = "**/recordings/speaker-preview";
	const receivedCounts: number[] = [];
	await window.route(allRoute, (route) => route.fulfill({ json: recordings }));
	await window.route(previewRoute, (route) => {
		const request = route.request();
		if (request.method() !== "POST") return route.fallback();
		receivedCounts.push(request.postDataJSON().speaker_count);
		if (receivedCounts.length === 1) {
			return route.fulfill({ status: 500, headers: { "Cache-Control": "no-store" }, json: { detail: "테스트 분석 실패" } });
		}
		return route.fulfill({ status: 200, headers: { "Cache-Control": "no-store" }, json: {
			ok: true,
			segments: [
				{ start: 0, end: 3, speaker: "SPEAKER_00" },
				{ start: 3, end: 8, speaker: "SPEAKER_01" },
			],
			registered_names: { SPEAKER_00: "등록 화자 이름" },
		} });
	});

	const readDocument = () => window.evaluate((path) => window.app.vault.adapter.read(path), documentPath);
	await window.evaluate(async ({ path, content }) => {
		const existing = window.app.vault.getFileByPath(path);
		if (existing) await window.app.vault.modify(existing, content);
		else await window.app.vault.create(path, content);
	}, { path: documentPath, content: original });
	try {
		await openSidePanel(window);
		await window.getByRole("button", { name: "새로고침" }).click();
		const entry = window.locator(".meetnote-recording-item").filter({ hasText: "화자 재분석 테스트" });
		const modal = window.locator(".modal").filter({ hasText: "참석자 수" });
		const openPreview = async () => {
			await entry.getByRole("button", { name: "화자 재분석", exact: true }).click();
			await modal.getByRole("spinbutton", { name: "참석자 수" }).fill("2");
			await modal.getByRole("button", { name: "재분석", exact: true }).click();
		};

		await openPreview();
		await expect(modal.getByRole("status")).toHaveText("테스트 분석 실패");
		await expect.poll(readDocument).toBe(original);
		await modal.getByRole("button", { name: "취소", exact: true }).click();

		await openPreview();
		await expect(modal.getByRole("status")).toContainText("분석된 화자 2명");
		await expect(modal.getByRole("combobox", { name: "00:00:04 ~ 00:00:05 화자 표기" })).toHaveValue("");
		await modal.screenshot({ path: testInfo.outputPath("speaker-preview.png") });
		await modal.getByRole("button", { name: "취소", exact: true }).click();
		await expect.poll(readDocument).toBe(original);

		await openPreview();
		await expect(modal.getByRole("combobox", { name: "00:00:01 화자 표기" })).toHaveValue("SPEAKER_00");
		await window.evaluate((path) => window.app.vault.adapter.append(path, "\n추가 편집"), documentPath);
		await modal.getByRole("button", { name: "화자 표기 적용" }).click();
		await expect(modal.getByRole("status")).toContainText("회의록이 바뀌었습니다");
		await expect.poll(readDocument).toBe(original + "\n추가 편집");
		await modal.getByRole("button", { name: "취소", exact: true }).click();
		await window.evaluate(({ path, content }) => window.app.vault.adapter.write(path, content), { path: documentPath, content: original });

		await openPreview();
		await expect(modal.getByRole("combobox", { name: "00:00:01 화자 표기" })).toHaveValue("SPEAKER_00");
		await modal.getByRole("button", { name: "화자 표기 적용" }).click();
		await expect.poll(readDocument).toBe(original.replace("**화자1**: 줄 안의", "**등록 화자 이름**: 줄 안의"));
		expect(receivedCounts).toEqual([2, 2, 2, 2]);
	} finally {
		await window.unroute(allRoute);
		await window.unroute(previewRoute);
		await window.evaluate(async (path) => {
			if (await window.app.vault.adapter.exists(path)) await window.app.vault.adapter.remove(path);
		}, documentPath);
	}
});

test("회의록 전환과 늦은 응답에 따라 현재 회의의 명단만 표시", async () => {
	const { window } = await connectObsidian();
	const paths = ["_test_참석자_A.md", "_test_참석자_B.md", "_test_개인_메모.md"];
	const wavs = ["/test/A.wav", "/test/B.wav"];
	const recordings = wavs.map((path, index) => ({
		path, filename: path.split("/").pop(), processed: true, document_path: paths[index],
		document_name: `회의 ${index + 1}`, created: 1710000000, duration_minutes: 1,
	}));
	const requests = {
		all: "**/recordings/all**",
		last: "**/speakers/last-meeting?*",
		manual: "**/participants/manual?*",
		add: "**/participants/add",
		pending: "**/recordings/pending?*",
		process: "**/process-file",
	};
	let releaseFirst = () => {};
	let requestHeld = false;
	const firstResponse = new Promise<void>((resolve) => { releaseFirst = resolve; });
	let releaseSave = () => {};
	const saveResponse = new Promise<void>((resolve) => { releaseSave = resolve; });
	const manualNames = new Map<string, Array<{ name: string; email: string }>>();
	let savedWav = "";
	let releaseProcessing = () => {};
	const processingResponse = new Promise<void>((resolve) => { releaseProcessing = resolve; });
	let processingStarted = false;
	await window.route(requests.all, (route) => route.fulfill({ json: { recordings } }));
	await window.route(requests.pending, (route) => route.fulfill({ json: {
		recordings: [{
			path: "/test/pending.wav", filename: "pending.wav", document_path: paths[0], document_name: "처리할 회의",
			created: 1710000100, duration_minutes: 1,
		}],
	} }));
	await window.route(requests.process, async (route) => {
		if (route.request().method() !== "POST") return route.fallback();
		processingStarted = true;
		await processingResponse;
		await route.fulfill({ json: { ok: true, segments: 0, segments_data: [] } });
	});
	await window.route(requests.last, async (route) => {
		const wav = new URL(route.request().url()).searchParams.get("wav_path");
		const isFirst = wav === wavs[0];
		if (isFirst && !requestHeld) {
			requestHeld = true;
			await firstResponse;
		}
		await route.fulfill({ json: {
			available_labels: ["SPEAKER_00"], speaker_map: { SPEAKER_00: isFirst ? "첫 회의 화자" : "둘째 회의 화자" },
		} });
	});
	await window.route(requests.manual, (route) => {
		const wav = new URL(route.request().url()).searchParams.get("wav_path") || "";
		return route.fulfill({ json: { participants: manualNames.get(wav) || [] } });
	});
	await window.route(requests.add, async (route) => {
		const data: { wav_path: string; name: string; email: string } = route.request().postDataJSON();
		savedWav = data.wav_path;
		await saveResponse;
		manualNames.set(savedWav, [{ name: data.name, email: data.email }]);
		await route.fulfill({ json: { ok: true } });
	});

	const content = ["---", "type: meeting", "participants:", "  - 기존 참석자", "---", "", "> 참석자: 기존 참석자", "", original].join("\n");
	const openNote = (path: string) => window.evaluate(async (path) => {
		const { vault, workspace } = window.app;
		await workspace.getLeaf(false).openFile(vault.getFileByPath(path));
	}, path);
	await window.evaluate(async ({ paths, content }) => {
		for (const path of paths) {
			const text = path === paths[2] ? "# 개인 메모" : content;
			const existing = window.app.vault.getFileByPath(path);
			if (existing) await window.app.vault.modify(existing, text);
			else await window.app.vault.create(path, text);
		}
	}, { paths, content });
	try {
		await openSidePanel(window);
		const roster = window.locator(".meetnote-active-participants");
		await openNote(paths[0]);
		await expect.poll(() => requestHeld).toBe(true);
		await openNote(paths[1]);
		await expect(roster).toHaveCount(0);
		releaseFirst();
		await expect(roster).toContainText("둘째 회의 화자");
		await expect(roster).not.toContainText("첫 회의 화자");
		await openNote(paths[0]);
		await expect(roster).toContainText("첫 회의 화자");

		await roster.getByPlaceholder("이름 입력", { exact: true }).fill("수동 참석자");
		await roster.getByRole("button", { name: "추가", exact: true }).click();
		await expect.poll(() => savedWav).toBe(wavs[0]);
		await openNote(paths[1]);
		releaseSave();
		await expect.poll(() => window.evaluate((path) => window.app.vault.adapter.read(path), paths[0])).toContain("수동 참석자");
		expect(await window.evaluate((path) => window.app.vault.adapter.read(path), paths[1])).toBe(content);
		await expect(roster).not.toContainText("수동 참석자");
		await openNote(paths[2]);
		await expect(roster).toHaveCount(0);
		await openNote(paths[0]);
		await expect(roster).toContainText("수동 참석자");
		const pending = window.locator(".meetnote-recording-item").filter({ hasText: "처리할 회의" });
		await pending.getByRole("button", { name: "처리", exact: true }).click();
		await expect.poll(() => processingStarted).toBe(true);
		await openNote(paths[1]);
		releaseProcessing();
		await expect(window.locator(".notice").filter({ hasText: "처리 완료" })).toBeVisible();
		expect(await window.evaluate(() => window.app.workspace.getActiveFile()?.path)).toBe(paths[1]);
		await expect(roster).toContainText("둘째 회의 화자");
	} finally {
		releaseFirst();
		releaseSave();
		releaseProcessing();
		for (const route of Object.values(requests)) await window.unroute(route);
		await window.evaluate(async (paths) => {
			for (const path of paths) {
				const file = window.app.vault.getFileByPath(path);
				if (file) await window.app.vault.delete(file);
			}
		}, paths);
	}
});
