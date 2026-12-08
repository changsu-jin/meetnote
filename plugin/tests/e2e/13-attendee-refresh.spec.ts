import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { connectObsidian, openSidePanel } from "../helpers/obsidian";

const note = "---\ntype: meeting\nparticipants: []\n---\n\n> 참석자: 없음\n";
test("열린 회의의 명단과 늦은 처리·편집 응답을 구분한다", async () => {
	const { window } = await connectObsidian();
	const id = randomUUID();
	const recordings = ["A", "B", "Unlinked"].map((name, index) => ({
		path: `/synthetic/${name}.wav`,
		document_path: name === "Unlinked" ? "" : `_test_attendees_${id}_${name}.md`,
		document_name: name,
		filename: `${name}.wav`,
		created: index + 1,
		duration_minutes: 1,
		processed: name !== "B",
	}));
	const [a, b, unlinked] = recordings;
	const preview = `_test_attendees_${id}_plain.md`;
	const participants = new Map(recordings.map((rec) => [rec.path, [`${rec.document_name} 참석자`]]));
	const serverUrl = await window.evaluate(() => {
		const { app } = window as Window & {
			app?: { plugins: { plugins: Record<string, { settings: { serverUrl: string } }> } };
		};
		return app!.plugins.plugins.meetnote.settings.serverUrl;
	});
	const { origin } = new URL(serverUrl.replace(/^ws/, "http"));
	let releaseEdit = () => {};
	let releaseProcessing = () => {};
	let releaseRoster = () => {};
	const editGate = new Promise<void>((resolve) => { releaseEdit = resolve; });
	const processingGate = new Promise<void>((resolve) => { releaseProcessing = resolve; });
	const rosterGate = new Promise<void>((resolve) => { releaseRoster = resolve; });
	const edits: string[] = [];
	let processing = false;
	let bCompleted = false;
	let voiceName = "화자1";
	let holdRoster = false;
	let rosterRequested = false;

	const routePattern = `${origin}/**`;
	await window.route(routePattern, async (route) => {
		const url = new URL(route.request().url());
		const path = url.searchParams.get("wav_path") ?? "";
		let json: object = { ok: true };
		switch (url.pathname) {
			case "/recordings/all":
				json = { recordings: [a, unlinked, ...(bCompleted ? [{ ...b, processed: true }] : [])] };
				break;
			case "/recordings/pending":
				json = { recordings: bCompleted ? [] : [b] };
				break;
			case "/speakers":
				json = [];
				break;
			case "/speakers/last-meeting":
				json = path === b.path
					? { available_labels: ["SPEAKER_00"], speaker_map: { SPEAKER_00: voiceName } }
					: { available_labels: [], speaker_map: {} };
				break;
			case "/participants/manual":
				if (holdRoster && path === a.path) {
					holdRoster = false;
					rosterRequested = true;
					await rosterGate;
					json = { participants: [{ name: "이전 명단", email: "" }] };
					break;
				}
				json = { participants: (participants.get(path) ?? []).map((name) => ({ name, email: "" })) };
				break;
			case "/participants/add": {
				const edit = route.request().postDataJSON() as { wav_path: string; name: string };
				edits.push(edit.wav_path);
				await editGate;
				participants.get(edit.wav_path)?.push(edit.name);
				break;
			}
			case "/participants/remove": {
				const edit = route.request().postDataJSON() as { wav_path: string; name: string };
				edits.push(edit.wav_path);
				participants.set(edit.wav_path, (participants.get(edit.wav_path) ?? []).filter((name) => name !== edit.name));
				break;
			}
			case "/speakers/register": {
				const edit = route.request().postDataJSON() as { wav_path: string; name: string };
				edits.push(edit.wav_path);
				voiceName = edit.name;
				break;
			}
			case "/process-file":
				processing = true;
				await processingGate;
				bCompleted = true;
				json = { ok: true, segments: 0 };
				break;
		}
		await route.fulfill({ json, headers: { "Access-Control-Allow-Origin": "*" } });
	});

	const paths = [a.document_path, b.document_path, preview];
	const openNote = (path: string) => window.evaluate(async (path) => {
		const { workspace, vault } = (window as Window & { app?: import("obsidian").App }).app!;
		await workspace.getLeaf().openFile(vault.getFileByPath(path)!);
	}, path);
	const readNote = (path: string) => window.evaluate(async (path) => {
		const { vault } = (window as Window & { app?: import("obsidian").App }).app!;
		return vault.read(vault.getFileByPath(path)!);
	}, path);
	const context = window.locator(".meetnote-speaker-context");
	const participant = (name: string) => window.locator(".meetnote-participant-name")
		.getByText(name, { exact: true });
	const buttonIn = (name: string, action: string) => window.locator(".meetnote-recording-item")
		.filter({ has: window.locator(".meetnote-recording-title", { hasText: new RegExp(`^${name}$`) }) })
		.getByRole("button", { name: action, exact: true });

	try {
		await window.evaluate(async ({ paths, note, preview }) => {
			const { vault } = (window as Window & { app?: import("obsidian").App }).app!;
			for (const path of paths) await vault.create(path, path === preview ? "# 일반 노트\n" : note);
		}, { paths, note, preview });
		await openNote(b.document_path);
		await openSidePanel(window);
		await expect(context).toHaveCount(0);
		await buttonIn("B", "처리").click();
		await expect.poll(() => processing).toBe(true);

		await openNote(a.document_path);
		await expect(context).toContainText("A");
		releaseProcessing();
		await expect(buttonIn("B", "참석자")).toBeVisible();
		await expect(context).toContainText("A");
		await expect(participant("A 참석자")).toBeVisible();

		await window.getByPlaceholder("이름 입력", { exact: true }).fill("추가 참석자");
		await window.getByRole("button", { name: "추가", exact: true }).click();
		await expect.poll(() => edits).toEqual([a.path]);
		await openNote(b.document_path);
		await expect(context).toContainText("B");
		releaseEdit();
		await expect.poll(() => readNote(a.document_path)).toContain("추가 참석자");
		await expect(context).toContainText("B");
		await expect(participant("B 참석자")).toBeVisible();
		expect(await readNote(b.document_path)).toBe(note);

		await openNote(a.document_path);
		await expect(context).toContainText("A");
		await expect(participant("추가 참석자")).toBeVisible();
		await window.locator(".meetnote-participant-row").filter({ hasText: "추가 참석자" })
			.getByRole("button", { name: "삭제" }).click();
		await expect(participant("추가 참석자")).toHaveCount(0);
		expect(edits).toEqual([a.path, a.path]);
		expect(await readNote(a.document_path)).not.toContain("추가 참석자");

		await openNote(preview);
		await expect(context).toHaveCount(0);
		holdRoster = true;
		await openNote(a.document_path);
		await expect.poll(() => rosterRequested).toBe(true);
		await openNote(b.document_path);
		await openNote(a.document_path);
		releaseRoster();
		await expect(participant("A 참석자")).toBeVisible();
		await expect(participant("이전 명단")).toHaveCount(0);
		await openNote(preview);
		await expect(context).toHaveCount(0);
		await buttonIn("Unlinked", "참석자").click();
		await expect(context).toContainText("Unlinked");
		await buttonIn("B", "참석자").click();
		await expect(context).toContainText("B");
		await expect.poll(() => window.evaluate(() =>
			(window as Window & { app?: import("obsidian").App }).app!.workspace.getActiveFile()?.path,
		)).toBe(b.document_path);
		await window.locator(".meetnote-participant-row").filter({ hasText: "화자1" })
			.getByPlaceholder("이름 입력", { exact: true }).fill("음성 참석자");
		await window.getByRole("button", { name: "음성 참석자 저장" }).click();
		await expect(participant("음성 참석자")).toBeVisible();
		expect(edits).toEqual([a.path, a.path, b.path]);
		expect(await readNote(b.document_path)).toContain("음성 참석자");
		await openNote(preview);
		await expect(context).toHaveCount(0);
	} finally {
		releaseEdit();
		releaseProcessing();
		releaseRoster();
		await window.unroute(routePattern);
		await window.evaluate(async (paths) => {
			const { vault } = (window as Window & { app?: import("obsidian").App }).app!;
			for (const path of paths) {
				const file = vault.getFileByPath(path);
				if (file) await vault.delete(file);
			}
		}, paths);
	}
});
