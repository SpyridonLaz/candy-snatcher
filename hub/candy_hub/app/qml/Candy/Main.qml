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
    property int listId: 0               // one of the user's lists
    property int before: Window.Windowed

    readonly property bool roomy: width >= 1160     // the library fits beside the chat; else the chat lies over it
    readonly property bool full: visibility === Window.FullScreen
    function setFull(wanted) {
        if (wanted === full) return
        if (wanted) { before = visibility; showFullScreen() }
        else if (before === Window.Maximized) showMaximized()
        else showNormal()
    }
    property int wantedVideo: 0         // an agent asked for it; it plays as soon as the list has it
    function go(where, which, group, own) {
        wantedVideo = 0
        library.pick([], "")
        listId = own || 0
        site = group || ""
        kind = which || ""
        place = where
        if (where === "library") library.focusGrid()
    }

    // The agent may open something while the user types the next message: the words keep going to the chat.
    function keepTyping(work) { const typing = talk.typing; work(); if (typing) talk.focusField() }
    function toggleChat() {
        if (!chat.state.offered) return
        if (!talk.visible) talk.open()
        else if (!talk.typing && talk.ready) talk.focusField()
        else talk.close()
    }

    function present(view) {
        player.hide()
        go("library", view.kind, view.site, view.list)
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
        if (!visible) { player.hide(); voice.stop() }
    }
    onVisibilityChanged: (visibility) => { if (visibility === Window.Minimized) voice.stop() }
    // The microphone can't tell a video's sound from the user.
    readonly property bool loud: player.playing && !player.muted && player.volume > 0
    onLoudChanged: voice.deaf(loud)
    function toggleVoice() {
        if (voice.state.on) { voice.stop(); return }
        if (!chat.state.offered || full) return
        if (!talk.visible) talk.open()
        if (talk.ready) talk.talk()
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
        listId: window.listId
        talking: talk.visible
        onChosen: (where, which, group, own) => window.go(where, which, group, own)
        onChatWanted: talk.visible ? talk.close() : talk.open()
    }
    Item {
        enabled: !player.visible
        anchors { left: sidebar.right; right: parent.right; rightMargin: talk.visible && window.roomy ? talk.width : 0; top: parent.top; bottom: parent.bottom }
        Library {
            id: library
            anchors.fill: parent
            visible: window.place === "library"
            kind: window.kind
            site: window.site
            listId: window.listId
            quiet: player.visible
            onOpened: (itemId) => player.show(itemId)
            onNeedsFolder: window.go("settings")
            onEverythingWanted: window.go("library")
        }
        Downloads { anchors.fill: parent; visible: window.place === "downloads"; onSettingsWanted: { window.go("settings"); settings.showPrograms() } }
        Preferences { id: settings; anchors.fill: parent; visible: window.place === "settings" }
    }
    Chat {
        id: talk
        anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
        width: window.roomy ? 380 : 360
        covered: card.visible && card.inChat ? card.height + Theme.l : 0
        opacity: window.full ? 0 : 1
        enabled: !window.full
        onClosed: if (player.visible) player.forceActiveFocus(); else if (window.place === "library") library.focusGrid()
        onItemWanted: (itemId) => window.play(itemId)
        onVoiceSetupWanted: { player.hide(); window.go("settings"); settings.showVoice() }
    }
    Player {
        id: player
        anchors { fill: parent; rightMargin: talk.visible && !window.full ? talk.width : 0 }
        full: window.full
        onFullWanted: (wanted) => window.setFull(wanted)
        onClosed: (itemId) => { window.setFull(false); library.reveal(itemId) }
    }
    ApprovalCard {
        id: card
        readonly property bool inChat: talk.visible && talk.ready && !window.full
        width: inChat ? talk.width - 2 * Theme.l : 400
        anchors { right: parent.right; bottom: parent.bottom; margins: inChat ? Theme.l : Theme.xl }
        anchors.bottomMargin: inChat ? talk.foot + 2 * Theme.l : Theme.xl + (player.visible ? player.controls : 0)
    }
    VoiceBar {
        visible: voice.state.on && window.full       // elsewhere the chat shows it
        onVideo: true
        width: 300
        anchors { top: parent.top; right: parent.right; margins: Theme.l }
    }
    ListBox { id: filing }
    Connections { target: lists; function onAsked(itemId, title) { filing.ask(itemId, title) } }
    Toast { id: toast }

    Connections {
        target: hub
        function onSaid(text, bad) { toast.say(text, bad) }
        function onViewWanted(view) { window.keepTyping(() => window.present(view)) }
        function onPlayWanted(itemId) { window.keepTyping(() => window.play(itemId)) }
        function onLibraryChanged() {
            videos.refresh(library.atTop && !player.visible)
            queued.refresh(true); failed.refresh(true); unsupported.refresh(true); skipped.refresh(true)
        }
    }
    Connections { target: chat; function onSaid(text) { toast.say(text, true) } }
    Connections { target: voice; function onSaid(text) { toast.say(text, true) } }
    Connections {
        target: videos
        function onCountChanged() {
            const itemId = window.wantedVideo
            if (itemId && videos.indexOf(itemId) >= 0) { window.wantedVideo = 0; window.keepTyping(() => player.show(itemId)) }
        }
    }
    Shortcut { sequences: [StandardKey.Find]; enabled: !player.visible; onActivated: { window.go("library", window.kind, window.site, window.listId); library.focusSearch() } }
    Shortcut { sequence: "Ctrl+J"; enabled: !window.full; onActivated: window.toggleChat() }
    Shortcut { sequence: "Ctrl+M"; autoRepeat: false; onActivated: window.toggleVoice() }
    Shortcut { sequence: "Ctrl+1"; enabled: !player.visible; onActivated: window.go("library") }
    Shortcut { sequence: "Ctrl+2"; enabled: !player.visible; onActivated: window.go("downloads") }
    Shortcut { sequence: "Ctrl+3"; enabled: !player.visible; onActivated: window.go("settings") }
    Component.onCompleted: { voice.check(); queued.show("", "", "newest"); failed.show("", "", "newest"); unsupported.show("", "", "newest"); skipped.show("", "", "newest") }
}
