import SwiftUI
import AppKit
import AVFoundation
import AVKit
import UniformTypeIdentifiers

struct StickerDraft: Identifiable, Codable, Equatable {
    var id = UUID()
    var image: String
    var audio: String? = nil
    var frame: Double = 0
    var start: Double = 0
    var length: Double = 3
    var crop = false
    var zoom = 1.0
    var offsetX = 0.0
    var offsetY = 0.0
    var rotation = 0
    var mirrored = false
    var animated = false
    var syncAudio = true
    var isVideo: Bool { ["mp4","mov","m4v","avi","mkv","webm","mpeg","mpg"].contains(URL(fileURLWithPath:image).pathExtension.lowercased()) }
    var emoji = "🎵"
    var title: String { URL(fileURLWithPath: image).lastPathComponent }
}
struct PackSpec: Codable { var name: String; var items: [StickerDraft] }
struct PreparedPack: Codable {
    var directory: String; var name: String; var draftIDs: [UUID]; var audioCount: Int
    func isAnimated(in drafts: [StickerDraft]) -> Bool {
        let ids = Set(draftIDs)
        return drafts.contains { ids.contains($0.id) && $0.animated }
    }
    static func choose(_ packs: [PreparedPack], drafts: [StickerDraft], animated: Bool) -> PreparedPack? {
        packs.first(where: { $0.isAnimated(in:drafts) == animated }) ?? packs.first
    }
}
struct PreparedState: Codable {
    var imported = false
    var attached = false
}
struct SavedSession: Codable {
    var pack: PackSpec
    var selected: UUID?
    var preparedPath: String?
    var preparedName: String
    var imported: Bool
    var attached: Bool
    var root: String
    var packs: [PreparedPack]? = nil
    var states: [String:PreparedState]? = nil
    var preferredAnimated: Bool? = nil

    // RC4 published sequentially. Earlier entries in its queue were finished.
    var restoredStates: [String:PreparedState] {
        if let states { return states }
        var result: [String:PreparedState] = [:]
        if let path = preparedPath {
            if let packs, let i = packs.firstIndex(where: { $0.directory == path }) {
                for pack in packs.prefix(i) { result[pack.directory] = PreparedState(imported:true,attached:true) }
            }
            result[path] = PreparedState(imported:imported,attached:attached)
        }
        return result
    }
}
struct LocalPack: Codable, Identifiable {
    var id = UUID()
    var session: SavedSession
}
struct PackLibrary: Codable {
    var active: UUID
    var projects: [LocalPack]
    var validActiveProject: LocalPack? {
        guard Set(projects.map(\.id)).count == projects.count else { return nil }
        return projects.first(where: { $0.id == active })
    }
    mutating func save(_ project: LocalPack) {
        if let i = projects.firstIndex(where: { $0.id == project.id }) { projects[i] = project }
        else { projects.append(project) }
        active = project.id
    }
}
struct RecoveryEntry: Decodable, Identifiable {
    var journal: String; var state: String; var recorded_state: String; var count: Int; var created: String
    var id: String { journal }
}
struct EngineError: LocalizedError { var message: String; var errorDescription: String? { message } }

@MainActor final class Studio: NSObject, ObservableObject, AVAudioRecorderDelegate {
    @Published var drafts: [StickerDraft] = []
    @Published var selected: UUID?
    @Published var name = "Soundstick Audio"
    @Published var work: URL?
    @Published var preparedPacks: [PreparedPack] = []
    @Published private(set) var projects: [LocalPack] = []
    @Published private(set) var activeProject = UUID()
    @Published private(set) var preparedStates: [String:PreparedState] = [:]
    @Published var preferredAnimated = false
    private var libraryReadFailed = false
    @Published var preparedName = ""
    @Published var busy = false
    @Published var message = "Add an image or video to begin."
    @Published var error = false
    @Published var imported = false
    @Published var attached = false
    @Published var recording = false
    @Published var verified = false
    @Published var waitingForImport = false
    @Published var readinessText = "Run setup check to inspect dependencies and WhatsApp compatibility."
    @Published var recoveryEntries: [RecoveryEntry] = []
    @Published var recoverySelection: String?
    private var cancelWait = false
    var whatsAppVersion: String {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier:"net.whatsapp.WhatsApp"), let bundle=Bundle(url:url) else { return "Not detected" }
        return bundle.infoDictionary?["CFBundleShortVersionString"] as? String ?? "Unknown"
    }
    var firstLaunch: Bool { !UserDefaults.standard.bool(forKey:"Soundstick.onboardingSeenRC2") }
    func finishOnboarding() { UserDefaults.standard.set(true,forKey:"Soundstick.onboardingSeenRC2") }
    @Published var videoDuration: Double = 0
    @Published var audioDuration: Double = 0
    @Published var journal: URL?
    @Published var clipPlayer: AVPlayer?
    @Published var root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Group Containers/group.net.whatsapp.WhatsApp.shared")
    private var recorder: AVAudioRecorder?
    private var recordID: UUID?
    private var player: AVAudioPlayer?
    private let appDir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Soundstick")
    private let lastJournal = "Soundstick.lastJournal"
    var currentIndex: Int? { drafts.firstIndex { $0.id == selected } }
    private var sessionURL: URL { appDir.appendingPathComponent("PackLibrary.json") }
    private var legacySessionURL: URL { appDir.appendingPathComponent("Session.json") }
    var packIndex: Int? { preparedPacks.firstIndex { $0.directory == work?.path } }
    var pendingImport: Bool { imported && !attached }
    var libraryAvailable: Bool { !libraryReadFailed }
    var canManagePacks: Bool { !busy && !recording && !pendingImport && !libraryReadFailed }
    func state(for pack: PreparedPack) -> PreparedState {
        if work?.path == pack.directory { return PreparedState(imported:imported,attached:attached) }
        return preparedStates[pack.directory] ?? PreparedState()
    }
    func formatLabel(_ pack: PreparedPack) -> String {
        pack.isAnimated(in:drafts) ? "Animated" : "Static"
    }
    var selectedPrepared: (directory: URL, index: Int)? {
        guard let id = selected else { return nil }
        if let pack = preparedPacks.first(where: { $0.draftIDs.contains(id) }), let i = pack.draftIDs.firstIndex(of:id) { return (URL(fileURLWithPath:pack.directory),i) }
        if preparedPacks.isEmpty, let work, let i = currentIndex { return (work,i) }
        return nil
    }
    var mixedPack: Bool { Set(drafts.map(\.animated)).count > 1 }
    var canPrepare: Bool { !drafts.isEmpty && !recording && !pendingImport && !libraryReadFailed }
    override init() {
        super.init()
        if let value = UserDefaults.standard.string(forKey: lastJournal) { journal = URL(fileURLWithPath: value) }
        if let value = UserDefaults.standard.string(forKey: "Soundstick.root") { root = URL(fileURLWithPath: value) }
        let source = FileManager.default.fileExists(atPath:sessionURL.path) ? sessionURL : legacySessionURL
        if FileManager.default.fileExists(atPath:source.path) {
            do {
                let data = try Data(contentsOf:source)
                let decoder = JSONDecoder()
                if let library = try? decoder.decode(PackLibrary.self,from:data),
                   let project = library.validActiveProject {
                    projects = library.projects; activeProject = project.id; restore(project.session)
                } else {
                    guard source == legacySessionURL else { throw EngineError(message:"Invalid pack library.") }
                    let session = try decoder.decode(SavedSession.self,from:data)
                    restore(session)
                    projects = [LocalPack(id:activeProject,session:snapshot())]
                    // Original RC4 Session.json remains untouched.
                    try persistSession()
                }
                message = pendingImport ? "Resume the selected pack or discard its preparation." : "Restored your saved pack library."
            } catch {
                libraryReadFailed = true
                say("Could not load the pack library. Existing session files were not overwritten: \(error.localizedDescription)",error:true)
            }
        } else { projects = [LocalPack(id:activeProject,session:snapshot())] }
    }
    private func restore(_ session: SavedSession) {
        stopPreview(); clipPlayer = nil; videoDuration = 0; audioDuration = 0
        name = session.pack.name; drafts = session.pack.items
        selected = drafts.contains(where:{$0.id == session.selected}) ? session.selected : drafts.first?.id
        work = nil; preparedPacks = []; preparedName = ""; imported = false; attached = false; verified = false; preparedStates = [:]
        preferredAnimated = session.preferredAnimated ?? (drafts.first?.animated ?? false)
        guard session.root == root.path, let path = session.preparedPath else { return }
        let projectsPath = appDir.appendingPathComponent("Projects").path + "/"
        func valid(_ path: String) -> Bool {
            let url = URL(fileURLWithPath:path).standardizedFileURL
            return url.path.hasPrefix(projectsPath) && FileManager.default.fileExists(atPath:url.appendingPathComponent("manifest.json").path) && FileManager.default.fileExists(atPath:url.appendingPathComponent("pack.json").path)
        }
        guard valid(path) else { return }
        let packs = session.packs ?? []
        if !packs.isEmpty {
            guard packs.allSatisfy({ valid($0.directory) }), packs.contains(where: { $0.directory == path }) else { return }
        }
        work = URL(fileURLWithPath:path); preparedName = session.preparedName; preparedPacks = packs
        preparedStates = session.restoredStates
        let state = preparedStates[path] ?? PreparedState(imported:session.imported,attached:session.attached)
        imported = state.imported; attached = state.attached
    }
    private func snapshot() -> SavedSession {
        var states = preparedStates
        if let work { states[work.path] = PreparedState(imported:imported,attached:attached) }
        return SavedSession(pack:PackSpec(name:name,items:drafts),selected:selected,preparedPath:work?.path,preparedName:preparedName,imported:imported,attached:attached,root:root.path,packs:preparedPacks,states:states,preferredAnimated:preferredAnimated)
    }
    private func persistSession() throws {
        guard !libraryReadFailed else { throw EngineError(message:"Pack library could not be loaded. Refusing to overwrite it.") }
        let current = LocalPack(id:activeProject,session:snapshot())
        var updated = PackLibrary(active:activeProject,projects:projects)
        updated.save(current)
        try FileManager.default.createDirectory(at:appDir,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        try JSONEncoder().encode(updated).write(to:sessionURL,options:.atomic)
        projects = updated.projects
    }
    func saveSession() { do { try persistSession() } catch { say("Could not save your editing session: \(error.localizedDescription)",error:true) } }
    func switchProject(_ id: UUID) {
        guard canManagePacks, id != activeProject, let project = projects.first(where: { $0.id == id }) else { return }
        do { try persistSession(); activeProject = id; restore(project.session); try persistSession(); say("Opened \(name).") }
        catch { say(error.localizedDescription,error:true) }
    }
    func renameProject(_ value: String) {
        guard !pendingImport, !busy, !libraryReadFailed, name != value else { return }
        name = value; invalidate()
    }
    func duplicateProject() {
        guard canManagePacks else { return }
        do {
            try persistSession()
            var items = drafts; for i in items.indices { items[i].id = UUID() }
            activeProject = UUID()
            restore(SavedSession(pack:PackSpec(name:name+" copy",items:items),selected:items.first?.id,preparedPath:nil,preparedName:"",imported:false,attached:false,root:root.path))
            try persistSession(); say("Duplicated pack as a new local project.")
        } catch { say(error.localizedDescription,error:true) }
    }
    func deleteProject() {
        guard canManagePacks else { return }
        let oldProjects = projects, oldID = activeProject, oldSession = snapshot()
        projects.removeAll { $0.id == activeProject }
        if let next = projects.first { activeProject = next.id; restore(next.session) }
        else { activeProject = UUID(); restore(SavedSession(pack:PackSpec(name:"Soundstick Audio",items:[]),selected:nil,preparedPath:nil,preparedName:"",imported:false,attached:false,root:root.path)) }
        do { try persistSession(); say("Local pack removed. WhatsApp and original media were not changed.") }
        catch { projects = oldProjects; activeProject = oldID; restore(oldSession); say(error.localizedDescription,error:true) }
    }
    func selectPreparedPack(_ path: String) {
        guard !busy, !recording, !pendingImport, path != work?.path, let pack = preparedPacks.first(where: { $0.directory == path }) else { return }
        if let work { preparedStates[work.path] = PreparedState(imported:imported,attached:attached) }
        activatePrepared(pack); saveSession(); say("Selected \(pack.name). Only this pack will be published.")
    }
    private func activatePrepared(_ pack: PreparedPack) {
        let state = preparedStates[pack.directory] ?? PreparedState()
        work = URL(fileURLWithPath:pack.directory); preparedName = pack.name; imported = state.imported; attached = state.attached; verified = false
        preferredAnimated = formatLabel(pack) == "Animated"
        selected = pack.draftIDs.first
    }
    func selectFormat(_ animated: Bool) {
        guard !busy, !recording, !pendingImport, !libraryReadFailed else { return }
        preferredAnimated = animated
        if let pack = preparedPacks.first(where: { (formatLabel($0) == "Animated") == animated }) { selectPreparedPack(pack.directory) }
        saveSession()
    }
    func refreshDuration() async {
        videoDuration = 0; audioDuration = 0
        guard let i = currentIndex else { return }; let item = drafts[i]
        if item.isVideo, let d = try? await AVURLAsset(url:URL(fileURLWithPath:item.image)).load(.duration), !Task.isCancelled, selected == item.id, d.seconds.isFinite { videoDuration = max(0,d.seconds) }
        if let audio = item.audio, let d = try? await AVURLAsset(url:URL(fileURLWithPath:audio)).load(.duration), !Task.isCancelled, selected == item.id, d.seconds.isFinite { audioDuration = max(0,d.seconds) }
    }
    func addMedia(_ urls: [URL]) {
        guard !pendingImport else { return }
        for u in urls.prefix(max(0,30-drafts.count)) where u.isFileURL {
            guard let type = try? u.resourceValues(forKeys:[.contentTypeKey]).contentType, type.conforms(to:.image) || type.conforms(to:.movie) || type.conforms(to:.video) else { continue }
            var draft = StickerDraft(image:u.path)
            if draft.isVideo { draft.audio = u.path; draft.animated = true }
            drafts.append(draft); selected = draft.id
        }
        invalidate(); say("Select a sticker and edit its composition and sound.")
    }
    func duplicate() {
        guard let i=currentIndex, drafts.count < 30, !pendingImport else { return }
        var copy=drafts[i]; copy.id=UUID(); drafts.insert(copy,at:i+1); selected=copy.id; invalidate()
        say("Duplicated draft. Change its image or frame before publishing to avoid duplicate stickers.")
    }
    func reorder(_ delta: Int) {
        guard let i=currentIndex, drafts.indices.contains(i+delta), !pendingImport else { return }
        drafts.swapAt(i,i+delta); invalidate()
    }
    func discardPreparation() {
        invalidate(); say("Preparation cleared. Any pack already imported remains in WhatsApp.")
    }
    func invalidate() { player?.stop(); clipPlayer?.pause(); clipPlayer = nil; work = nil; preparedPacks = []; preparedStates = [:]; preparedName = ""; imported = false; attached = false; verified = false; saveSession() }
    func newDraft() {
        guard canManagePacks else { return }
        do {
            try persistSession(); activeProject = UUID()
            let existing = Set(projects.map { $0.session.pack.name })
            var candidate = "Soundstick Audio", number = 2
            while existing.contains(candidate) { candidate = "Soundstick Audio \(number)"; number += 1 }
            restore(SavedSession(pack:PackSpec(name:candidate,items:[]),selected:nil,preparedPath:nil,preparedName:"",imported:false,attached:false,root:root.path))
            try persistSession(); say("New pack created. Previous packs are saved in your library.")
        } catch { say(error.localizedDescription,error:true) }
    }
    func say(_ text: String, error: Bool = false) { self.message = text; self.error = error }
    func chooseMedia() {
        let p = NSOpenPanel(); p.allowedContentTypes = [.image, .movie, .video]; p.allowsMultipleSelection = true
        if p.runModal() == .OK { addMedia(p.urls) }
    }
    func chooseAudio() {
        guard let i = currentIndex else { return }
        let p = NSOpenPanel(); p.allowedContentTypes = [.audio,.movie,.video]; p.allowsMultipleSelection = false
        if p.runModal() == .OK, let url = p.url { drafts[i].audio = url.path; invalidate() }
    }
    func useVideoAudio() { guard let i = currentIndex else { return }; drafts[i].audio = drafts[i].image; invalidate() }
    func remove() {
        guard let i = currentIndex else { return }
        drafts.remove(at: i); selected = drafts.first?.id; invalidate()
    }
    func chooseRoot() {
        let p = NSOpenPanel(); p.canChooseDirectories = true; p.canChooseFiles = false; p.directoryURL = root
        if p.runModal() == .OK, let u = p.url { root = u; UserDefaults.standard.set(u.path, forKey: "Soundstick.root"); invalidate(); say("WhatsApp folder selected.") }
    }
    func move(x: Double,y: Double) {
        guard let i = currentIndex, !pendingImport else { return }
        drafts[i].offsetX = max(-1,min(1,x)); drafts[i].offsetY = max(-1,min(1,y)); invalidate()
    }
    func resetTransform() {
        guard let i = currentIndex else { return }
        drafts[i].zoom = 1; drafts[i].offsetX = 0; drafts[i].offsetY = 0; drafts[i].rotation = 0; drafts[i].mirrored = false; drafts[i].crop = false; invalidate()
    }
    func previewClip() {
        guard let media = selectedPrepared else { return }
        let url = media.directory.appendingPathComponent("\(media.index)-preview.mp4")
        guard FileManager.default.fileExists(atPath:url.path) else { say("Prepare the animated sticker first.",error:true); return }
        player?.stop(); clipPlayer = AVPlayer(url:url); clipPlayer?.play()
    }
    func set<T>(_ key: WritableKeyPath<StickerDraft,T>, _ value: T) {
        guard let i=currentIndex, !pendingImport else { return }
        drafts[i][keyPath:key]=value
        let frame=drafts[i].frame, start=drafts[i].start, length=drafts[i].length
        drafts[i].length=length.isFinite ? min(5,max(1,length)):3
        drafts[i].frame=drafts[i].isVideo && frame.isFinite ? max(0,frame):0
        drafts[i].start=start.isFinite ? max(0,start):0
        if videoDuration>0, drafts[i].isVideo {
            let end=drafts[i].animated ? max(0,videoDuration-drafts[i].length):max(0,videoDuration-0.1)
            drafts[i].frame=min(drafts[i].frame,end)
        }
        if audioDuration>0 { drafts[i].start=min(drafts[i].start,max(0,audioDuration-drafts[i].length)) }
        invalidate()
    }
    func call(_ arguments: [String]) async throws -> [String:Any] {
        guard let script = Bundle.main.url(forResource: "engine", withExtension: "py") else { throw EngineError(message:"Missing bundled local engine.") }
        let rootPath = root.path
        return try await Task.detached(priority: .userInitiated) {
            let p = Process(); p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            let runtime = script.deletingLastPathComponent().appendingPathComponent("Runtime/bin")
            p.arguments = ["python3",script.path,"--root",rootPath] + arguments
            var env = ProcessInfo.processInfo.environment; env["PATH"] = runtime.path + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:" + (env["PATH"] ?? "")
            p.environment = env
            let pipe = Pipe(); p.standardOutput = pipe; p.standardError = pipe
            try p.run(); let data = pipe.fileHandleForReading.readDataToEndOfFile(); p.waitUntilExit()
            guard p.terminationStatus == 0 else { throw EngineError(message:String(data:data,encoding:.utf8) ?? "Local engine failed.") }
            guard let obj = try JSONSerialization.jsonObject(with:data) as? [String:Any] else { throw EngineError(message:"Invalid engine response.") }; return obj
        }.value
    }
    func perform(_ action: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }; busy = true; error = false
        Task { do { try await action() } catch { say(error.localizedDescription,error:true) }; busy = false }
    }
    private func prepareNow() async throws {
        let spec = PackSpec(name:name,items:drafts)
        invalidate(); say("Preparing stickers · reusing unchanged media…")
        let dir = appDir.appendingPathComponent("Projects/"+UUID().uuidString)
        try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        let file = dir.appendingPathComponent("draft.json"); try JSONEncoder().encode(spec).write(to:file,options:.atomic)
        let result = try await call(["prepare-batch",file.path,dir.path])
        guard let raw = result["packs"] else { throw EngineError(message:"No prepared packs returned.") }
        let packs = try JSONDecoder().decode([PreparedPack].self,from:JSONSerialization.data(withJSONObject:raw))
        guard let chosen = PreparedPack.choose(packs,drafts:drafts,animated:preferredAnimated) else { throw EngineError(message:"No prepared packs returned.") }
        preparedPacks = packs
        activatePrepared(chosen); try persistSession()
        say("Prepared \(result["count"] ?? 0) stickers in \(preparedPacks.count) pack(s). Cache: \(result["cache_hits"] ?? 0) reused, \(result["cache_misses"] ?? 0) rendered.")
    }
    func prepare() {
        guard canPrepare else { return }
        perform { try await self.prepareNow() }
    }
    private func importNow() throws {
        guard !libraryReadFailed, let work, !attached else { throw EngineError(message:"Prepare an unpublished pack first.") }
        let data = try Data(contentsOf:work.appendingPathComponent("pack.json"))
        let pasteboard = NSPasteboard.general; pasteboard.clearContents()
        guard pasteboard.setData(data,forType:NSPasteboard.PasteboardType("net.whatsapp.third-party.sticker-pack")) else { throw EngineError(message:"Clipboard write failed.") }
        // Persist intent before opening the external application. Resume checks the DB, never blindly imports again.
        imported = true; verified = false; try persistSession()
        guard let url = URL(string:"whatsapp://stickerPack"), NSWorkspace.shared.open(url) else { throw EngineError(message:"Could not open WhatsApp. Use Retry import after checking WhatsApp.") }
        say("Confirm the pack in WhatsApp. Soundstick will not simulate the confirmation.")
    }
    func importPack() { do { try importNow() } catch { say(error.localizedDescription,error:true) } }
    func retryImport() {
        guard let work, imported, !attached else { return }
        perform {
            if try await self.recoverCurrent(work) { return }
            let state=try await self.call(["import-state",work.path])
            guard state["state"] as? String == "waiting" else { throw EngineError(message:"This pack is already imported. Continue publishing instead.") }
            try self.importNow()
        }
    }
    private func recoverCurrent(_ dir: URL) async throws -> Bool {
        let result=try await call(["recovery",dir.path])
        let entries=try decodeRecovery(result)
        if entries.contains(where:{$0.state == "needs-review"}) { throw EngineError(message:"An earlier operation needs review. Open Settings & recovery before continuing.") }
        let applied=entries.filter{$0.state == "applied"}
        guard applied.count <= 1 else { throw EngineError(message:"Multiple recovery records match. Inspect them in Settings & recovery.") }
        if let entry=applied.first {
            finishAttachment(["journal":entry.journal,"attached":entry.count]); say("Recovered a completed attachment. No database changes were repeated."); return true
        }
        return false
    }
    func cancelPublishingWait() { cancelWait=true; say("Stopping the wait. Your prepared pack remains available.") }
    func publishAutomatically() {
        guard !drafts.isEmpty, !recording, !libraryReadFailed, !attached else { return }
        perform {
            self.cancelWait=false
            if self.work == nil { try await self.prepareNow() }
            if let dir=self.work {
                let recovered: Bool
                if self.attached { recovered=true } else { recovered=try await self.recoverCurrent(dir) }
                if recovered {
                    self.say("Selected pack already published. Other packs are unchanged."); return
                }
                var state=try await self.call(["import-state",dir.path])
                if state["state"] as? String == "waiting" {
                    if !self.imported { try self.importNow() }
                    self.waitingForImport=true
                    defer { self.waitingForImport=false }
                    self.say("Confirm the import in WhatsApp. Waiting for the exact prepared pack (up to 90 seconds)…")
                    let deadline=ProcessInfo.processInfo.systemUptime+90
                    while state["state"] as? String == "waiting" && ProcessInfo.processInfo.systemUptime<deadline && !self.cancelWait {
                        try await Task.sleep(nanoseconds:1_000_000_000)
                        if self.cancelWait { break }
                        state=try await self.call(["import-state",dir.path])
                    }
                    self.waitingForImport=false
                    if self.cancelWait { self.say("Paused. Resume publishing when ready; no audio was attached to this pack."); return }
                    guard state["state"] as? String == "ready" else { throw EngineError(message:"Import not detected. Confirm in WhatsApp, then resume; use Retry import only if the dialog was dismissed.") }
                }
                guard state["state"] as? String == "ready" else { throw EngineError(message:"Unexpected import status.") }
                self.imported=true; self.verified=true; try self.persistSession()
                if (state["matched"] as? Int ?? -1)==0 {
                    self.attached=true; self.verified=false; self.saveSession(); self.say("Silent pack verified. No changes needed.")
                } else {
                    self.requestWhatsAppQuit()
                    do {
                        let r=try await self.call(["attach",dir.path,"--close-whatsapp"])
                        self.finishAttachment(r); try await self.reopenForPublishing()
                        if r["warning"] != nil { return }
                    } catch { throw EngineError(message:error.localizedDescription + " Reopen WhatsApp manually after reviewing the error.") }
                }
                self.say("Selected pack published. Other packs are unchanged. Test playback in WhatsApp."); return
            }
        }
    }
    private func decodeRecovery(_ result:[String:Any]) throws -> [RecoveryEntry] {
        guard let rows=result["backups"] else { throw EngineError(message:"Invalid recovery response.") }
        return try JSONDecoder().decode([RecoveryEntry].self,from:JSONSerialization.data(withJSONObject:rows))
    }
    func scanRecovery() {
        perform {
            self.recoveryEntries=try self.decodeRecovery(try await self.call(["recovery"]))
            self.say("Found \(self.recoveryEntries.count) backup journal(s). Only matching, applied records can be rolled back.")
        }
    }
    func selectRecovery() {
        guard let entry=recoveryEntries.first(where:{$0.id==recoverySelection}),entry.state=="applied" else { return }
        journal=URL(fileURLWithPath:entry.journal); UserDefaults.standard.set(entry.journal,forKey:lastJournal); say("Selected recovery journal. Review and approve rollback.")
    }
    func revealBackups() {
        let dir=appDir.appendingPathComponent("Backups")
        do { try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700]); NSWorkspace.shared.activateFileViewerSelecting([dir]) }
        catch { say(error.localizedDescription,error:true) }
    }
    func setupCheck() {
        perform {
            let r=try await self.call(["readiness"])
            let tools=(r["tools"] as? [String:Bool] ?? [:]).sorted{$0.key<$1.key}.map{"\($0.key): \($0.value ? "Ready" : "Missing")"}.joined(separator:" · ")
            let caps=(r["capabilities"] as? [String:Bool] ?? [:]).sorted{$0.key<$1.key}.map{"\($0.key): \($0.value ? "Ready" : "Unavailable")"}.joined(separator:" · ")
            self.readinessText="Python \(r["python"] ?? "Unknown")\n\(tools)\n\(caps)\nDatabase: \(r["schema"] ?? "Unknown")\nAudio folder: \(r["audio_directory"] as? Bool == true ? "Ready" : "Missing — created during verified attachment")"
        }
    }
    func exportDiagnostics() {
        let panel=NSSavePanel(); panel.nameFieldStringValue="Soundstick-diagnostics.json"; panel.allowedContentTypes=[.json]
        guard panel.runModal() == .OK,let url=panel.url else { return }
        perform {
            var r=try await self.call(["diagnostics"])
            r["app_release"]="0.4.0-rc5"; r["macOS"]=ProcessInfo.processInfo.operatingSystemVersionString; r["whatsapp_version"]=self.whatsAppVersion
            // Explicit allowlist from readiness, not raw stderr, paths, identifiers or database contents.
            let data=try JSONSerialization.data(withJSONObject:r,options:[.prettyPrinted,.sortedKeys]); try data.write(to:url,options:.atomic)
            self.say("Exported a redacted diagnostic report. Review it before sharing.")
        }
    }
    func checkProcesses() { perform { let r = try await self.call(["process-status"]); self.say("WhatsApp processes: \(r["running"] ?? 0). Unidentified: \(r["unidentified"] ?? 0).") } }
    func checkDatabase() { perform { let r = try await self.call(["status"]); self.say("Schema check passed. Existing audio assets: \(r["audio_assets"] ?? 0).") } }
    func verifyImport() {
        guard let work, imported, !attached else { return }
        perform {
            if try await self.recoverCurrent(work) { return }
            let result = try await self.call(["status",work.path])
            if let i = self.packIndex, self.preparedPacks[i].audioCount == 0 {
                self.attached = true; self.verified = false; self.saveSession(); self.say("Silent pack verified. No database changes needed.")
            } else {
                self.verified = true
                self.say("Verified \(result["matched"] ?? 0) audio stickers. Quit WhatsApp and attach sound.")
            }
        }
    }
    private func requestWhatsAppQuit() {
        let apps = NSRunningApplication.runningApplications(withBundleIdentifier:"net.whatsapp.WhatsApp")
        for app in apps { _ = app.terminate() }
        say("Closing WhatsApp and checking its processes. If it does not exit, Soundstick will stop it before writing…")
    }
    func quitAndAttach() {
        guard let work, imported, !attached, verified else { return }
        perform {
            if try await self.recoverCurrent(work) { return }
            self.say("Rechecking the imported pack before closing WhatsApp…")
            _ = try await self.call(["status",work.path])
            self.requestWhatsAppQuit()
            do { let r=try await self.call(["attach",work.path,"--close-whatsapp"]); self.finishAttachment(r); self.openWhatsApp() }
            catch { throw EngineError(message:error.localizedDescription + " Reopen WhatsApp manually after reviewing the error.") }
        }
    }
    private func finishAttachment(_ r:[String:Any]) {
        if let p=r["journal"] as? String { journal=URL(fileURLWithPath:p); UserDefaults.standard.set(p,forKey:lastJournal) }
        attached=true; verified=false
        var sessionWarning: String?
        do { try persistSession() } catch { sessionWarning="Session save failed; use Resume publishing to recover the committed journal." }
        let stopped = r["shutdown"] as? String == "force-killed" ? " WhatsApp required a forced stop." : ""
        let warning = [r["warning"] as? String,sessionWarning].compactMap{$0}.joined(separator:" ")
        say("Attached \(r["attached"] ?? 0) audio assets. Test the sticker in your own chat." + stopped + (warning.isEmpty ? "" : " " + warning),error:!warning.isEmpty)
    }
    func rollback() {
        guard let journal else { return }
        perform {
            self.requestWhatsAppQuit()
            let r = try await self.call(["rollback",journal.path,"--close-whatsapp"])
            if let path=r["work"] as? String {
                if path == self.work?.path { self.attached=false; self.verified=false }
                if self.preparedStates[path] != nil { self.preparedStates[path] = PreparedState(imported:true,attached:false) }
                for i in self.projects.indices where self.projects[i].id != self.activeProject {
                    var session = self.projects[i].session
                    if session.preparedPath == path || (session.packs ?? []).contains(where: { $0.directory == path }) {
                        var states = session.restoredStates; states[path] = PreparedState(imported:true,attached:false); session.states = states
                        if session.preparedPath == path { session.attached=false; session.imported=true }
                        self.projects[i].session = session
                    }
                }
            }
            let warning = r["warning"] as? String
            self.say("Rolled back \(r["rolled_back"] ?? 0) audio assets. Backups and media retained." + (warning.map { " \($0)" } ?? ""),error:warning != nil)
            self.journal = nil; UserDefaults.standard.removeObject(forKey:self.lastJournal); self.saveSession()
            self.openWhatsApp()
        }
    }
    func chooseJournal() {
        let p = NSOpenPanel(); p.allowedContentTypes = [.json]; p.directoryURL = appDir.appendingPathComponent("Backups")
        if p.runModal() == .OK { journal = p.url; UserDefaults.standard.set(p.url?.path,forKey:lastJournal) }
    }
    private func reopenForPublishing() async throws {
        guard let url=NSWorkspace.shared.urlForApplication(withBundleIdentifier:"net.whatsapp.WhatsApp") else { throw EngineError(message:"Audio attached, but WhatsApp could not be located. Open it manually, then resume.") }
        _ = try await NSWorkspace.shared.openApplication(at:url,configuration:NSWorkspace.OpenConfiguration())
    }
    func openWhatsApp() { if let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier:"net.whatsapp.WhatsApp") { NSWorkspace.shared.openApplication(at:url,configuration:NSWorkspace.OpenConfiguration(),completionHandler: { _, failure in
        if let failure { Task { @MainActor in self.say(self.message + " Could not reopen WhatsApp: " + failure.localizedDescription + " Open it manually.",error:true) } }
    }) } else if let url = URL(string:"whatsapp://"), !NSWorkspace.shared.open(url) { say(message + " Could not reopen WhatsApp. Open it manually.",error:true) } }
    func preview() {
        guard let media = selectedPrepared else { return }
        let url = media.directory.appendingPathComponent("\(media.index).wav")
        do { player = try AVAudioPlayer(contentsOf:url); player?.play() } catch { say("No prepared audio for this sticker.",error:true) }
    }
    func stopPreview() { player?.stop(); clipPlayer?.pause() }
    func exportPrepared() {
        guard let media = selectedPrepared else { return }
        let panel=NSOpenPanel(); panel.canChooseDirectories=true; panel.canChooseFiles=false; panel.canCreateDirectories=true
        guard panel.runModal() == .OK, let dir=panel.url else { return }
        do {
            let target=dir.appendingPathComponent("Soundstick-"+String(UUID().uuidString.prefix(8)))
            try FileManager.default.createDirectory(at:target,withIntermediateDirectories:false)
            for ext in ["webp","ogg","png","wav","-preview.mp4"] {
                let suffix=ext.hasPrefix("-") ? ext : "."+ext
                let source=media.directory.appendingPathComponent("\(media.index)"+suffix)
                if FileManager.default.fileExists(atPath:source.path) { try FileManager.default.copyItem(at:source,to:target.appendingPathComponent("Sticker"+suffix)) }
            }
            NSWorkspace.shared.activateFileViewerSelecting([target]); say("Exported the selected sticker and its available media.")
        } catch { say(error.localizedDescription,error:true) }
    }
    func toggleRecording() {
        if recording { recorder?.stop(); return }
        guard let i = currentIndex else { return }; let id = drafts[i].id
        AVCaptureDevice.requestAccess(for:.audio) { granted in
            Task { @MainActor in
                guard granted else { self.say("Enable microphone access in System Settings.",error:true); return }
                guard self.selected == id, !self.busy, !self.pendingImport else { return }
                do {
                    let folder = self.appDir.appendingPathComponent("Recordings"); try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
                    let url = folder.appendingPathComponent(UUID().uuidString+".m4a")
                    let settings:[String:Any] = [AVFormatIDKey:kAudioFormatMPEG4AAC,AVSampleRateKey:48000,AVNumberOfChannelsKey:1,AVEncoderAudioQualityKey:AVAudioQuality.high.rawValue]
                    self.recorder = try AVAudioRecorder(url:url,settings:settings); self.recorder?.delegate = self; self.recordID = id
                    guard self.recorder?.record(forDuration:5) == true else { throw EngineError(message:"Could not record audio.") }; self.recording = true
                } catch { self.say(error.localizedDescription,error:true) }
            }
        }
    }
    nonisolated func audioRecorderDidFinishRecording(_ recorder: AVAudioRecorder, successfully flag: Bool) {
        let path = recorder.url.path
        Task { @MainActor in
            self.recording = false
            if flag, let i = self.drafts.firstIndex(where:{$0.id == self.recordID}) { self.drafts[i].audio = path; self.drafts[i].start = 0; self.drafts[i].length = 5; self.invalidate(); self.say("Recording saved. Prepare to preview.") }
            else { self.say("Recording failed.",error:true) }
        }
    }
}

struct MediaThumbnail: View {
    let path: String
    var body: some View {
        Group { if let image = NSImage(contentsOfFile:path) { Image(nsImage:image).resizable().aspectRatio(contentMode:.fit) } else { Image(systemName:"film").font(.largeTitle).foregroundStyle(.secondary) } }
    }
}

private enum SourceFramePreview {
    static func fallback(path: String, frame: Double) async throws -> Data {
        guard let script = Bundle.main.url(forResource:"engine",withExtension:"py") else {
            throw EngineError(message:"Preview engine not found.")
        }
        let runtime = script.deletingLastPathComponent().appendingPathComponent("Runtime/bin")
        return try await Task.detached(priority:.userInitiated) {
            let p = Process()
            p.executableURL = URL(fileURLWithPath:"/usr/bin/env")
            let directory = FileManager.default.temporaryDirectory.appendingPathComponent("Soundstick-preview-"+UUID().uuidString,isDirectory:true)
            try FileManager.default.createDirectory(at:directory,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
            defer { try? FileManager.default.removeItem(at:directory) }
            let output = directory.appendingPathComponent("frame.png")
            p.arguments = ["python3",script.path,"preview-frame",path,String(frame),output.path]
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = runtime.path + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:" + (env["PATH"] ?? "")
            p.environment = env
            let pipe = Pipe()
            p.standardOutput = pipe; p.standardError = pipe
            try p.run()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            p.waitUntilExit()
            guard p.terminationStatus == 0 else {
                throw EngineError(message:String(data:data,encoding:.utf8) ?? "FFmpeg preview failed.")
            }
            return try Data(contentsOf:output)
        }.value
    }
}

struct StickerCanvas: View {
    let item: StickerDraft
    let onMove: (Double,Double) -> Void
    let onZoom: (Double) -> Void
    @State private var image: NSImage?
    @State private var failed = false
    @State private var previewError = ""
    @GestureState private var drag = CGSize.zero
    @GestureState private var magnification = 1.0
    var body: some View {
        GeometryReader { geo in
            let side = min(geo.size.width,geo.size.height)
            ZStack {
                Canvas { context,size in
                    let tile: CGFloat = 14
                    for y in 0..<Int(ceil(size.height/tile)) {
                        for x in 0..<Int(ceil(size.width/tile)) {
                            context.fill(Path(CGRect(x:CGFloat(x)*tile,y:CGFloat(y)*tile,width:tile,height:tile)),with:.color(Color.gray.opacity((x+y)%2==0 ? 0.24 : 0.10)))
                        }
                    }
                }
                if let image, image.size.width > 0, image.size.height > 0 {
                    let rotated = item.rotation % 2 != 0
                    let w = rotated ? image.size.height : image.size.width
                    let h = rotated ? image.size.width : image.size.height
                    let scale = (item.crop ? max(side/w,side/h) : min(side/w,side/h)) * CGFloat(item.zoom*magnification)
                    Image(nsImage:image).resizable()
                        .frame(width:image.size.width*scale,height:image.size.height*scale)
                        .rotationEffect(.degrees(Double(item.rotation)*90))
                        .scaleEffect(x:item.mirrored ? -1 : 1,y:1)
                        .offset(x:CGFloat(item.offsetX)*side+drag.width,y:CGFloat(item.offsetY)*side+drag.height)
                } else if failed { VStack(spacing:8) { Image(systemName:"exclamationmark.triangle").font(.title2); Text("Preview unavailable").font(.caption); Text(previewError).font(.caption2).lineLimit(4).multilineTextAlignment(.center).padding(.horizontal,12) }.foregroundStyle(.secondary) } else { ProgressView().controlSize(.small) }
                Path { p in
                    for fraction in [CGFloat(1.0/3.0),CGFloat(2.0/3.0)] {
                        p.move(to:CGPoint(x:side*fraction,y:0)); p.addLine(to:CGPoint(x:side*fraction,y:side))
                        p.move(to:CGPoint(x:0,y:side*fraction)); p.addLine(to:CGPoint(x:side,y:side*fraction))
                    }
                }.stroke(.white.opacity(0.35),lineWidth:0.6).allowsHitTesting(false)
            }
            .frame(width:side,height:side).clipped()
            .overlay(Rectangle().stroke(.white.opacity(0.25),lineWidth:1)).contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance:0).updating($drag) { value,state,_ in state=value.translation }.onEnded { value in
                onMove(item.offsetX+Double(value.translation.width/side),item.offsetY+Double(value.translation.height/side))
            })
            .simultaneousGesture(MagnificationGesture().updating($magnification) { value,state,_ in state=Double(value) }.onEnded { value in onZoom(max(0.25,min(4,item.zoom*Double(value)))) })
        }
        .task(id:item.image+"#"+String(item.frame)) {
            failed = false
            previewError = ""
            image = nil
            if !item.isVideo {
                image = NSImage(contentsOfFile:item.image)
                failed = image == nil
                if failed { previewError = "Image could not be decoded. Reselect the source." }
                return
            }
            // Debounce scrub events and ignore results from obsolete selections.
            do { try await Task.sleep(nanoseconds:120_000_000) } catch { return }
            let asset = AVURLAsset(url:URL(fileURLWithPath:item.image))
            let generator = AVAssetImageGenerator(asset:asset)
            generator.appliesPreferredTrackTransform = true
            generator.maximumSize = CGSize(width:1024,height:1024)
            generator.requestedTimeToleranceBefore = CMTime(seconds:0.25,preferredTimescale:600)
            generator.requestedTimeToleranceAfter = CMTime(seconds:0.25,preferredTimescale:600)
            let requested = item.frame.isFinite ? max(0,item.frame) : 0
            do {
                var seek = requested
                if let track = try await asset.loadTracks(withMediaType:.video).first {
                    let range = try await track.load(.timeRange)
                    let start = range.start.seconds
                    let end = CMTimeRangeGetEnd(range).seconds
                    if start.isFinite, end.isFinite, end > start {
                        seek = min(max(requested,start),max(start,end-0.001))
                    }
                }
                try Task.checkCancellation()
                let result = try await generator.image(at:CMTime(seconds:seek,preferredTimescale:600))
                if !Task.isCancelled {
                    image = NSImage(cgImage:result.image,size:NSSize(width:CGFloat(result.image.width),height:CGFloat(result.image.height)))
                }
            } catch {
                guard !Task.isCancelled else { return }
                do {
                    let png = try await SourceFramePreview.fallback(path:item.image,frame:requested)
                    guard !Task.isCancelled else { return }
                    guard let decoded = NSImage(data:png) else { throw EngineError(message:"FFmpeg returned an unreadable image.") }
                    image = decoded
                } catch {
                    if !Task.isCancelled { image = nil; failed = true; previewError = error.localizedDescription }
                }
            }
        }
    }
}
struct EditorSection<Content:View>: View {
    let title: String
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment:.leading,spacing:10) { Text(title).font(.headline); content }
            .padding(14).frame(maxWidth:.infinity,alignment:.leading)
            .background(Color.secondary.opacity(0.07),in:RoundedRectangle(cornerRadius:12))
    }
}
struct ClipTimeline: View {
    let title: String
    let duration: Double
    let start: Double
    let length: Double
    let onStart: (Double)->Void
    let onLength: ((Double)->Void)?
    var body: some View {
        VStack(alignment:.leading,spacing:6) {
            HStack { Text(title).font(.caption.weight(.medium)); Spacer(); Text("\(start, specifier:"%.2f")s – \(min(duration,start+length), specifier:"%.2f")s").font(.caption.monospacedDigit()).foregroundStyle(.secondary) }
            GeometryReader { geo in
                let w=max(1,geo.size.width)
                let total=max(0.01,duration)
                let begin=max(0,min(w,w*CGFloat(start/total)))
                let width=max(3,min(w-begin,w*CGFloat(length/total)))
                ZStack(alignment:.leading) {
                    RoundedRectangle(cornerRadius:6).fill(.secondary.opacity(0.15))
                    HStack { ForEach(0..<11) { tick in Rectangle().fill(.secondary.opacity(tick%5==0 ? 0.6:0.22)).frame(width:1,height:tick%5==0 ? 18:8); if tick<10 { Spacer(minLength:0) } } }.padding(.horizontal,4)
                    RoundedRectangle(cornerRadius:5).fill(.mint.opacity(0.3)).overlay(RoundedRectangle(cornerRadius:5).stroke(.mint,lineWidth:1)).frame(width:width).offset(x:begin)
                    Rectangle().fill(.mint).frame(width:3).offset(x:begin)
                }.contentShape(Rectangle()).gesture(DragGesture(minimumDistance:0).onChanged { v in onStart(max(0,min(max(0,duration-max(0.05,length)),Double(v.location.x/w)*duration))) })
            }.frame(height:30)
            HStack { Text("0:00"); Spacer(); Text("\(duration, specifier:"%.1f")s") }.font(.caption2.monospacedDigit()).foregroundStyle(.secondary)
            if let onLength { HStack { Text("Length").font(.caption); Slider(value:Binding(get:{length},set:onLength),in:1...max(1.01,min(5,duration)),step:0.1); Text("\(length, specifier:"%.1f")s").font(.caption.monospacedDigit()).frame(width:42,alignment:.trailing) } }
        }
    }
}
struct StudioView: View {
    @StateObject private var studio = Studio()
    @State private var confirmAttach = false
    @State private var confirmPublish = false
    @State private var confirmRollback = false
    @State private var confirmDiscard = false
    @State private var confirmDelete = false
    @State private var showClip = false
    @State private var showRendered = false
    @State private var showSettings = false
    private var stage: Int { studio.attached ? 4 : studio.verified ? 3 : studio.imported ? 2 : studio.work != nil ? 1 : 0 }
    var body: some View {
        HSplitView {
            sidebar.frame(minWidth:220,idealWidth:250,maxWidth:310)
            ScrollView { VStack(alignment:.leading,spacing:18) {
                HStack { VStack(alignment:.leading,spacing:3) { Text("Sticker studio").font(.largeTitle.bold()); Text("Create, edit and publish locally.").foregroundStyle(.secondary) }; Spacer(); if studio.busy { ProgressView().controlSize(.small) }; Button { showSettings=true } label: { Image(systemName:"gearshape") }.help("Settings and recovery") }
                if let i=studio.currentIndex { editor(studio.drafts[i]).disabled(studio.pendingImport) }
                else { emptyState }
                publishPanel
            }.padding(24) }.frame(minWidth:720)
        }.disabled(studio.busy || !studio.libraryAvailable)
        .safeAreaInset(edge:.bottom) {
            if studio.waitingForImport { HStack { ProgressView().controlSize(.small); Text("Waiting for WhatsApp import confirmation…"); Spacer(); Button("Pause",action:studio.cancelPublishingWait) }.padding().background(.regularMaterial) }
        }
        .onAppear { if studio.libraryAvailable && studio.firstLaunch { showSettings=true; studio.finishOnboarding(); studio.setupCheck() } }
        .task(id:studio.currentIndex.map { "\(studio.drafts[$0].id)-\(studio.drafts[$0].audio ?? "")" }) { await studio.refreshDuration() }
        .onChange(of:studio.selected) { studio.stopPreview(); studio.saveSession() }
        .onChange(of:studio.drafts) { studio.saveSession() }
        .sheet(isPresented:$showRendered) {
            VStack(spacing:16) {
                Text("Rendered sticker").font(.title2.bold())
                if let media=studio.selectedPrepared, let image=NSImage(contentsOf:media.directory.appendingPathComponent("\(media.index).png")) {
                    Image(nsImage:image).resizable().aspectRatio(contentMode:.fit).frame(width:420,height:420).background(Color.gray.opacity(0.2),in:RoundedRectangle(cornerRadius:10))
                }
                Text("Exported first frame, before WebP compression.").font(.caption).foregroundStyle(.secondary)
                Button("Done") { showRendered=false }.keyboardShortcut(.defaultAction)
            }.padding(24)
        }
        .sheet(isPresented:$showClip,onDismiss:{studio.clipPlayer?.pause(); studio.clipPlayer=nil}) {
            VStack { if let player=studio.clipPlayer { VideoPlayer(player:player).frame(width:480,height:480) }; Button("Done") { showClip=false }.keyboardShortcut(.defaultAction) }.padding()
        }
        .sheet(isPresented:$showSettings) { settings }
        .alert("Publish selected pack?",isPresented:$confirmPublish) {
            Button("Cancel",role:.cancel) {}; Button("Publish") { studio.publishAutomatically() }
        } message: { Text("Confirm the selected native import in WhatsApp. Other packs will not be imported. Soundstick will then close WhatsApp and, if necessary, force-stop remaining processes, back up and modify its local sticker database, and reopen it. Save any unsent work first. This unofficial integration may break after updates. No messages will be sent automatically.") }
        .alert("Quit WhatsApp and attach audio?",isPresented:$confirmAttach) {
            Button("Cancel",role:.cancel) {}; Button("Quit, back up and attach") { studio.quitAndAttach() }
        } message: { Text("Save any unsent work first. Soundstick requests a normal quit, then terminates or force-kills remaining WhatsApp processes if necessary. Unsaved work may be lost. It verifies that WhatsApp has stopped, backs up the database, attaches only matched stickers, and reopens WhatsApp. This unofficial integration is version-dependent.") }
        .alert("Undo the attachment?",isPresented:$confirmRollback) {
            Button("Cancel",role:.cancel) {}; Button("Rollback",role:.destructive) { studio.rollback() }
        } message: { Text("Save unsent work first. Soundstick will quit WhatsApp and force-stop it if necessary, which may lose unsaved work. Rollback stops if affected records changed. Backups are retained. Already sent messages are not retracted.") }
        .alert("Delete this local pack?",isPresented:$confirmDelete) {
            Button("Cancel",role:.cancel) {}; Button("Delete local pack",role:.destructive) { studio.deleteProject() }
        } message: { Text("This removes the draft project from Soundstick. Imported WhatsApp packs, original files, prepared files and recovery backups remain untouched.") }
        .alert("Discard this prepared session?",isPresented:$confirmDiscard) {
            Button("Cancel",role:.cancel) {}; Button("Discard preparation",role:.destructive) { studio.discardPreparation() }
        } message: { Text("This unlocks editing. Any sticker pack already imported stays in WhatsApp; remove unwanted packs there.") }
        .frame(minWidth:980,minHeight:680)
    }
    var sidebar: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack(spacing:9) { Image(systemName:"waveform.circle.fill").font(.system(size:33)).foregroundStyle(.mint); VStack(alignment:.leading,spacing:1) { Text("Soundstick").font(.title2.bold()); Text("STUDIO  /  LOCAL").font(.caption2.weight(.semibold)).foregroundStyle(.secondary) } }
            HStack { Text("MY PACKS").font(.caption2.weight(.semibold)).foregroundStyle(.secondary); Spacer(); Button(action:studio.newDraft) { Label("New pack",systemImage:"folder.badge.plus") }.controlSize(.small).help("New saved pack").disabled(!studio.canManagePacks) }
            Picker("Saved pack",selection:Binding(get:{studio.activeProject},set:studio.switchProject)) {
                ForEach(studio.projects) { project in
                    Text("\(project.session.pack.name) · \(project.session.pack.items.count)").tag(project.id)
                }
            }.labelsHidden().disabled(!studio.canManagePacks)
            HStack {
                TextField("Pack name",text:Binding(get:{studio.name},set:studio.renameProject)).disabled(!studio.canManagePacks)
                Menu { Button("Duplicate pack",action:studio.duplicateProject); Button("Delete local pack",role:.destructive) { confirmDelete=true } } label: { Image(systemName:"ellipsis.circle") }.fixedSize().disabled(!studio.canManagePacks)
            }
            Divider()
            Text("STICKERS").font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
            HStack { Button { studio.chooseMedia() } label: { Label("Add media",systemImage:"plus") }.keyboardShortcut("o",modifiers:.command).disabled(studio.pendingImport || studio.drafts.count>=30); Spacer(); Text("\(studio.drafts.count)/30").font(.caption.monospacedDigit()).foregroundStyle(.secondary) }
            List(selection:$studio.selected) {
                ForEach(studio.drafts) { item in
                    HStack(spacing:10) { MediaThumbnail(path:item.image).frame(width:42,height:42).background(.quaternary,in:RoundedRectangle(cornerRadius:7)); VStack(alignment:.leading,spacing:4) { Text(item.title).lineLimit(1); HStack(spacing:5) { Image(systemName:item.animated ? "film":"photo"); if item.audio != nil { Image(systemName:"waveform").foregroundStyle(.mint) }; Text(item.audio == nil ? "Silent":"Audio source") }.font(.caption2).foregroundStyle(.secondary) } }.tag(item.id)
                }
            }.listStyle(.sidebar)
            HStack { Button { studio.duplicate() } label: { Image(systemName:"plus.square.on.square") }.help("Duplicate draft").disabled(studio.selected==nil || studio.drafts.count>=30); Button { studio.reorder(-1) } label: { Image(systemName:"chevron.up") }.help("Move up").disabled((studio.currentIndex ?? 0)==0); Button { studio.reorder(1) } label: { Image(systemName:"chevron.down") }.help("Move down").disabled(studio.currentIndex == nil || studio.currentIndex == studio.drafts.count-1); Spacer(); Button(role:.destructive) { studio.remove() } label: { Image(systemName:"trash") }.help("Remove draft").disabled(studio.selected==nil) }.disabled(studio.pendingImport)
            Divider()
            Label("Edits saved on this Mac",systemImage:"internaldrive").font(.caption).foregroundStyle(.secondary)
            Text("v0.4.0 RC5 • Release candidate").font(.caption2).foregroundStyle(.secondary)
        }.padding(16).dropDestination(for:URL.self) { urls,_ in guard !studio.pendingImport else { return false }; studio.addMedia(urls); return true }
    }
    var emptyState: some View {
        VStack(spacing:14) { Image(systemName:"photo.on.rectangle.angled").font(.system(size:46)).foregroundStyle(.mint); Text("Make something worth sending.").font(.title2.bold()); Text("Drop images or videos here to begin.").foregroundStyle(.secondary); Button("Choose media",action:studio.chooseMedia).buttonStyle(.borderedProminent) }.frame(maxWidth:.infinity,minHeight:300).background(.quaternary,in:RoundedRectangle(cornerRadius:16)).dropDestination(for:URL.self) { urls,_ in studio.addMedia(urls); return true }
    }
    func binding<T>(_ item:StickerDraft,_ key:WritableKeyPath<StickerDraft,T>) -> Binding<T> { Binding(get:{item[keyPath:key]},set:{studio.set(key,$0)}) }
    func editor(_ item: StickerDraft) -> some View {
        HStack(alignment:.top,spacing:16) {
            VStack(alignment:.leading,spacing:12) {
                HStack { Text("Composition").font(.headline); Spacer(); Text("512 × 512").font(.caption.monospacedDigit()).foregroundStyle(.secondary) }
                StickerCanvas(item:item,onMove:{studio.move(x:$0,y:$1)},onZoom:{studio.set(\.zoom,$0)}).frame(width:320,height:320).id(item.id).clipShape(RoundedRectangle(cornerRadius:9))
                HStack { Text("Fit"); Toggle("Fill",isOn:binding(item,\.crop)).toggleStyle(.switch).labelsHidden(); Text("Fill"); Spacer(); Button("Reset",action:studio.resetTransform).controlSize(.small) }.font(.caption)
                HStack { Image(systemName:"minus.magnifyingglass"); Slider(value:binding(item,\.zoom),in:0.25...4); Image(systemName:"plus.magnifyingglass"); Text("\(item.zoom, specifier:"%.2f")×").font(.caption.monospacedDigit()).frame(width:45) }
                HStack { Button { studio.set(\.rotation,(item.rotation+3)%4) } label: { Image(systemName:"rotate.left") }.help("Rotate left"); Button { studio.set(\.rotation,(item.rotation+1)%4) } label: { Image(systemName:"rotate.right") }.help("Rotate right"); Button { studio.set(\.mirrored,!item.mirrored) } label: { Label("Mirror",systemImage:"arrow.left.and.right") }; Spacer() }
                Text("Drag to position · Pinch to zoom").font(.caption).foregroundStyle(.secondary)
            }.padding(14).background(Color.secondary.opacity(0.07),in:RoundedRectangle(cornerRadius:12))
            VStack(alignment:.leading,spacing:12) {
                EditorSection(title:"Media") {
                    Text(item.title).font(.callout.weight(.medium)).lineLimit(2)
                    if item.isVideo {
                        Picker("Format",selection:binding(item,\.animated)) { Text("Static").tag(false); Text("Animated").tag(true) }.pickerStyle(.segmented)
                        if studio.videoDuration>0 {
                            ClipTimeline(title:item.animated ? "Video selection":"Still frame",duration:studio.videoDuration,start:item.frame,length:item.animated ? item.length:0,onStart:{studio.set(\.frame,$0)},onLength:item.animated ? { v in studio.set(\.length,v) }:nil)
                        }
                        HStack { Text(item.animated ? "Start (s)":"Frame (s)"); TextField("0",value:binding(item,\.frame),format:.number).frame(width:72) }
                    }
                    HStack { Text("Emoji"); TextField("Emoji",text:binding(item,\.emoji)).frame(width:70); Spacer() }
                }
                EditorSection(title:"Sound") {
                    Text(item.audio.map{URL(fileURLWithPath:$0).lastPathComponent} ?? "No audio selected").font(.caption).lineLimit(1).foregroundStyle(.secondary)
                    HStack { Button("Choose audio",action:studio.chooseAudio); if item.isVideo { Button("Original",action:studio.useVideoAudio) }; Button { studio.set(\.audio,nil as String?) } label: { Image(systemName:"xmark.circle") }.disabled(item.audio==nil).help("Remove audio") }
                    Button(action:studio.toggleRecording) { Label(studio.recording ? "Stop recording":"Record audio",systemImage:studio.recording ? "stop.circle.fill":"mic") }
                    if item.animated && item.audio==item.image { Toggle("Sync sound to video",isOn:binding(item,\.syncAudio)) }
                    let synced=item.animated && item.syncAudio && item.audio==item.image
                    if item.audio != nil && !synced {
                        if studio.audioDuration>0 { ClipTimeline(title:"Audio selection",duration:studio.audioDuration,start:item.start,length:item.length,onStart:{studio.set(\.start,$0)},onLength:item.animated ? nil : { v in studio.set(\.length,v) }) }
                        HStack { Text("Start (s)"); TextField("0",value:binding(item,\.start),format:.number).frame(width:72) }
                    }
                    if (!item.animated || studio.videoDuration<=0) && (studio.audioDuration<=0 || item.audio==nil) { HStack { Text("Length"); Slider(value:binding(item,\.length),in:1...5,step:0.1); Text("\(item.length, specifier:"%.1f")s").font(.caption.monospacedDigit()) } }
                    HStack { Button { studio.preview() } label: { Label("Preview sound",systemImage:"play.fill") }.disabled(studio.work==nil || item.audio==nil); Button { studio.stopPreview() } label: { Image(systemName:"stop.fill") }; if item.animated { Button("Play clip") { studio.previewClip(); showClip=studio.clipPlayer != nil }.disabled(studio.work==nil) } }
                }
            }.frame(maxWidth:.infinity,alignment:.leading)
        }
    }
    var publishPanel: some View {
        EditorSection(title:"Publish to WhatsApp") {
            HStack(spacing:0) { ForEach(Array(["Prepare","Import","Verify","Attach"].enumerated()),id:\.offset) { index,label in
                HStack(spacing:6) { Image(systemName:stage>index ? "checkmark.circle.fill": "\(index+1).circle").foregroundStyle(stage>index ? Color.mint:Color.secondary); Text(label).font(.caption.weight(stage==index ? .semibold:.regular)); if index<3 { Spacer(); Image(systemName:"chevron.right").font(.caption2).foregroundStyle(.tertiary); Spacer() } }
            } }
            if studio.mixedPack {
                Text("Choose which format to publish. The other format remains available.").font(.caption).foregroundStyle(.secondary)
                Picker("Pack format",selection:Binding(get:{studio.preferredAnimated},set:studio.selectFormat)) {
                    Text("Static (\(studio.drafts.filter { !$0.animated }.count))").tag(false)
                    Text("Animated (\(studio.drafts.filter { $0.animated }.count))").tag(true)
                }.pickerStyle(.segmented).disabled(studio.pendingImport || studio.recording)
            }
            if studio.preparedPacks.count > 1 {
                ForEach(studio.preparedPacks,id:\.directory) { pack in
                    let state = studio.state(for:pack)
                    HStack {
                        Image(systemName:studio.formatLabel(pack) == "Animated" ? "film" : "photo")
                        Text(pack.name).lineLimit(1); Spacer()
                        Text(state.attached ? "Published" : state.imported ? "Import pending" : "Ready").font(.caption).foregroundStyle(.secondary)
                        Button(studio.work?.path == pack.directory ? "Selected" : "Select") { studio.selectPreparedPack(pack.directory) }.disabled(studio.work?.path == pack.directory || studio.pendingImport || studio.recording)
                    }
                }
            }
            if let i=studio.packIndex { Text("Pack \(i+1) of \(studio.preparedPacks.count)").font(.caption.weight(.semibold)) }
            else if studio.drafts.contains(where:{$0.animated}) { Text("Animated delivery is experimental.").font(.caption).foregroundStyle(.orange) }
            if studio.pendingImport { Text("Editing and pack switching are paused for this pending import. Resume or discard the preparation; dismiss any WhatsApp import dialog first.").font(.caption).foregroundStyle(.secondary) }
            if !studio.drafts.isEmpty && !studio.attached {
                HStack {
                    Button { confirmPublish=true } label: { Label(studio.imported || studio.pendingImport ? "Resume publishing" : "Publish to WhatsApp",systemImage:"paperplane.fill") }.buttonStyle(.borderedProminent).controlSize(.large).disabled(studio.recording)
                    Text("Only the selected pack will be imported; Soundstick handles the rest.").font(.caption).foregroundStyle(.secondary)
                }
            }
            HStack {
                if stage==0 { Button(studio.mixedPack ? "Prepare both packs" : "Prepare sticker pack",action:studio.prepare).buttonStyle(.borderedProminent).disabled(!studio.canPrepare) }
                else if stage==1 { Button("Import into WhatsApp",action:studio.importPack).buttonStyle(.borderedProminent) }
                else if stage==2 { Button("Verify imported pack",action:studio.verifyImport); Button("Retry import",action:studio.retryImport) }
                else if stage==3 { Button("Quit, attach & reopen") { confirmAttach=true }.buttonStyle(.borderedProminent) }
                else { Label("Published",systemImage:"checkmark.seal.fill").foregroundStyle(.mint); Button("Open WhatsApp",action:studio.openWhatsApp) }
                Spacer(); if studio.work != nil { Button("Rendered frame") { showRendered=true }.disabled(studio.selected==nil); Button("Export media",action:studio.exportPrepared).disabled(studio.selected==nil); Button { confirmDiscard=true } label: { Image(systemName:"arrow.counterclockwise") }.help("Discard preparation") }
            }
            if !studio.preparedName.isEmpty { Text(studio.preparedName).font(.caption).textSelection(.enabled).foregroundStyle(.secondary) }
            HStack(alignment:.top) { Image(systemName:studio.error ? "exclamationmark.triangle.fill":"info.circle").foregroundStyle(studio.error ? Color.orange:Color.secondary); Text(studio.message).textSelection(.enabled).font(.callout); Spacer() }.padding(10).background(Color(nsColor:.windowBackgroundColor).opacity(0.75),in:RoundedRectangle(cornerRadius:8))
        }
    }
    var settings: some View {
        ScrollView {
            VStack(alignment:.leading,spacing:14) {
                Text("Setup, compatibility & recovery").font(.title2.bold())
                Text("WhatsApp version: \(studio.whatsAppVersion)").font(.headline)
                Text("Undocumented integration. A compatible database schema does not certify this version of WhatsApp.").font(.caption).foregroundStyle(.orange)
                Text(studio.root.path).font(.caption).textSelection(.enabled)
                HStack { Button("Choose WhatsApp folder",action:studio.chooseRoot).disabled(studio.pendingImport); Button("Run setup check",action:studio.setupCheck); Button("Open privacy settings") { if let url=URL(string:"x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles") { NSWorkspace.shared.open(url) } } }
                Text(studio.readinessText).font(.caption.monospaced()).textSelection(.enabled)
                Text("If access is denied, grant this Soundstick app Full Disk Access in System Settings. Missing encoders: install FFmpeg and WebP (or use a verified bundled runtime). No sudo is required.").font(.caption).foregroundStyle(.secondary)
                HStack { Button("Check compatibility",action:studio.checkDatabase); Button("Check processes",action:studio.checkProcesses); Button("Export diagnostics",action:studio.exportDiagnostics) }
                Divider(); Text("Recovery center").font(.headline)
                Text("Inspect previous operations without writing to WhatsApp. Rollback closes WhatsApp and may force-stop it; backups are retained.").foregroundStyle(.secondary)
                HStack { Button("Scan backups",action:studio.scanRecovery); Button("Show backups in Finder",action:studio.revealBackups) }
                if !studio.recoveryEntries.isEmpty {
                    List(selection:$studio.recoverySelection) {
                        ForEach(studio.recoveryEntries) { entry in
                            VStack(alignment:.leading) { Text(entry.created).font(.caption.monospaced()); Text("\(entry.state) · \(entry.count) assets · journal: \(entry.recorded_state)").font(.caption) }.tag(entry.id)
                        }
                    }.frame(height:150)
                    Button("Select for rollback",action:studio.selectRecovery).disabled(!studio.recoveryEntries.contains(where:{$0.id==studio.recoverySelection && $0.state=="applied"}))
                }
                Button("Open rollback journal",action:studio.chooseJournal)
                Button("Rollback selected attachment") { showSettings=false; confirmRollback=true }.disabled(studio.journal==nil || studio.pendingImport)
                Text(studio.message).font(.caption).textSelection(.enabled)
                if studio.busy { ProgressView().controlSize(.small) }
                HStack { Spacer(); Button("Done") { showSettings=false }.keyboardShortcut(.defaultAction) }
            }.padding(24).disabled(studio.busy)
        }.frame(width:620,height:650)
    }
}
@main struct SoundstickApp: App {
    var body: some Scene { WindowGroup { StudioView() }.defaultSize(width:1120,height:820) }
}
