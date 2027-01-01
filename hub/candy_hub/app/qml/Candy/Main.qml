import QtQuick
import QtCore

Window {
    id: window
    width: 1280; height: 820
    minimumWidth: 820; minimumHeight: 560
    title: "Candy Snatcher"
    color: Theme.back

    property string place: "library"   // library, downloads or settings
    property string kind: ""           // videos, pictures or both
    property string site: ""           // all videos of one site
    property int before: Window.Windowed

    readonly property bool full: visibility === Window.FullScreen
    function setFull(wanted) {
        if (wanted === full) return
        if (wanted) { before = visibility; showFullScreen() }
        else if (before === Window.Maximized) showMaximized()
        else showNormal()
    }
    property int wantedVideo: 0         // an agent asked for it; it plays as soon as the list has it
    function go(where, which, group) {
        wantedVideo = 0
        library.pick([], "")
        site = group || ""
        kind = which || ""
        place = where
        if (where === "library") library.focusGrid()
    }

    function present(view) {
        player.hide()
        go("library", view.kind, view.site)
        library.pick(view.ids, view.heading)
        library.search(view.words)
        videos.refresh(true)         // with what was saved since
    }
    function play(itemId) {
        if (videos.indexOf(itemId) >= 0) { player.show(itemId); return }
        present({ ids: [], words: "", site: "", kind: "", heading: "" })
        wantedVideo = itemId
    }

    onVisibleChanged: {
        hub.watch(visible)
        if (!visible) player.hide()
    }

    Settings {
        id: kept
        location: hub.settingsFile
        property alias width: window.width
        property alias height: window.height
        property alias tile: library.tile
        property alias sort: library.sort
        property alias folded: sidebar.folded
        property alias volume: player.volume
        property alias repeat: player.repeat
    }

    Sidebar {
        id: sidebar
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: 224
        enabled: !player.visible     // clicks go through to what lies behind
        place: window.place
        kind: window.kind
        site: window.site
        onChosen: (where, which, group) => window.go(where, which, group)
    }
    Item {
        enabled: !player.visible
        anchors { left: sidebar.right; right: parent.right; top: parent.top; bottom: parent.bottom }
        Library {
            id: library
            anchors.fill: parent
            visible: window.place === "library"
            kind: window.kind
            site: window.site
            quiet: player.visible
            onOpened: (itemId) => player.show(itemId)
            onNeedsFolder: window.go("settings")
            onEverythingWanted: window.go("library")
        }
        Downloads { anchors.fill: parent; visible: window.place === "downloads"; onSettingsWanted: { window.go("settings"); settings.showPrograms() } }
        Preferences { id: settings; anchors.fill: parent; visible: window.place === "settings" }
    }
    Player {
        id: player
        anchors.fill: parent
        full: window.full
        onFullWanted: (wanted) => window.setFull(wanted)
        onClosed: (itemId) => { window.setFull(false); library.reveal(itemId) }
    }
    ApprovalCard { anchors { right: parent.right; bottom: parent.bottom; margins: Theme.xl; bottomMargin: Theme.xl + (player.visible ? player.controls : 0) } }
    Toast { id: toast }

    Connections {
        target: hub
        function onSaid(text, bad) { toast.say(text, bad) }
        function onViewWanted(view) { window.present(view) }
        function onPlayWanted(itemId) { window.play(itemId) }
        function onLibraryChanged() {
            videos.refresh(library.atTop && !player.visible)
            queued.refresh(true); failed.refresh(true); unsupported.refresh(true); skipped.refresh(true)
        }
    }
    Connections {
        target: videos
        function onCountChanged() {
            const itemId = window.wantedVideo
            if (itemId && videos.indexOf(itemId) >= 0) { window.wantedVideo = 0; player.show(itemId) }
        }
    }
    Shortcut { sequences: [StandardKey.Find]; enabled: !player.visible; onActivated: { window.go("library", window.kind, window.site); library.focusSearch() } }
    Shortcut { sequence: "Ctrl+1"; enabled: !player.visible; onActivated: window.go("library") }
    Shortcut { sequence: "Ctrl+2"; enabled: !player.visible; onActivated: window.go("downloads") }
    Shortcut { sequence: "Ctrl+3"; enabled: !player.visible; onActivated: window.go("settings") }
    Component.onCompleted: { queued.show("", "", "newest"); failed.show("", "", "newest"); unsupported.show("", "", "newest"); skipped.show("", "", "newest") }
}
