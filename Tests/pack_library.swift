// Run via Scripts/test-pack-library.sh, which compiles the actual Codable models.
var tests = 0
func expect(_ condition: @autoclosure () -> Bool, _ label: String) {
    guard condition() else { fatalError(label) }
    tests += 1; print("PASS: \(label)")
}
let still = StickerDraft(image:"/test/still.png")
var animated = StickerDraft(image:"/test/movie.mp4"); animated.animated = true
let staticPack = PreparedPack(directory:"/test/static",name:"Static",draftIDs:[still.id],audioCount:1)
let animatedPack = PreparedPack(directory:"/test/animated",name:"Animated",draftIDs:[animated.id],audioCount:1)
let drafts = [still,animated]
let packs = [animatedPack,staticPack]
expect(PreparedPack.choose(packs,drafts:drafts,animated:false)?.directory == staticPack.directory,"Select static regardless of order")
expect(PreparedPack.choose(packs,drafts:drafts,animated:true)?.directory == animatedPack.directory,"Select animated independently")
expect(PreparedPack.choose([staticPack],drafts:drafts,animated:true)?.directory == staticPack.directory,"Single-format fallback")
expect(PreparedPack.choose([],drafts:drafts,animated:false) == nil,"Empty prepared list")
let legacy = SavedSession(pack:PackSpec(name:"Old",items:drafts),selected:animated.id,preparedPath:animatedPack.directory,preparedName:"Animated",imported:false,attached:false,root:"/test",packs:[staticPack,animatedPack])
let encoder = JSONEncoder(), decoder = JSONDecoder()
let data = try encoder.encode(legacy)
let restored = try decoder.decode(SavedSession.self,from:data)
expect(restored.restoredStates[staticPack.directory]?.attached == true,"Legacy sequential migration marks earlier pack finished")
expect(restored.restoredStates[animatedPack.directory]?.imported == false,"Legacy current unimported pack stays unimported")
var fresh = legacy
fresh.states = [staticPack.directory:PreparedState(imported:false,attached:false),animatedPack.directory:PreparedState(imported:true,attached:true)]
fresh.preferredAnimated = true
let first = LocalPack(session:fresh)
let second = LocalPack(session:SavedSession(pack:PackSpec(name:"Another",items:[still]),selected:still.id,preparedPath:nil,preparedName:"",imported:false,attached:false,root:"/test"))
var library = PackLibrary(active:first.id,projects:[first])
library.save(second)
expect(library.projects.count == 2 && library.active == second.id,"New project preserves previous project")
var renamed = second; renamed.session.pack.name = "Renamed"
library.save(renamed)
expect(library.projects.count == 2 && library.validActiveProject?.session.pack.name == "Renamed","Rename updates only active project")
library.save(first)
let roundTrip = try decoder.decode(PackLibrary.self,from:encoder.encode(library))
expect(roundTrip.validActiveProject?.session.restoredStates[staticPack.directory]?.attached == false,"Unpublished static pack stays unpublished after save and restore")
expect(roundTrip.validActiveProject?.session.restoredStates[animatedPack.directory]?.attached == true,"Published animation survives switching and restart")
expect(roundTrip.projects.first(where:{$0.id == second.id})?.session.pack.name == "Renamed","Other pack persists after switching")
expect(PackLibrary(active:first.id,projects:[first,first]).validActiveProject == nil,"Reject duplicate library IDs")
expect(PackLibrary(active:UUID(),projects:[first]).validActiveProject == nil,"Reject missing active project")
print("\(tests) pack library checks passed")
