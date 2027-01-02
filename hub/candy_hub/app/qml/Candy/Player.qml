import QtQuick
import QtQuick.Effects
import QtQuick.Layouts
import QtMultimedia

// Fills the window. The controls float over the video and hide while it plays.
Item {
    id: player
    property int itemId: 0
    property var video: ({})
    property bool full: false
    property bool repeat: true
    property real volume: 0.8
    property bool muted: false
    property bool awake: true        // the controls are showing
    property bool info: false
    property int picture: 0          // which one of a post
    readonly property var pictures: video.pictures || []
    readonly property bool still: pictures.length > 0
    readonly property alias controls: bar.height   // what the bar at the bottom covers
    readonly property bool playing: media.playbackState === MediaPlayer.PlayingState
    readonly property bool broken: still ? photo.status === Image.Error : media.error !== MediaPlayer.NoError
    readonly property int place: { videos.count; return visible ? videos.indexOf(itemId) : -1 }
    signal fullWanted(bool wanted)
    signal closed(int itemId)
    visible: false
    focus: visible

    function show(id) {
        const found = videos.at(videos.indexOf(id))
        if (found.itemId === undefined) return
        itemId = id
        picture = 0                  // before the new list comes
        video = found
        hub.inspect(id)
        media.stop()
        media.source = found.pictures.length ? "" : found.source
        if (!visible) { visible = true; opening.restart() }
        forceActiveFocus()
        if (!still) media.play()
        wake()
    }
    function turn(by) { picture = (picture + by + pictures.length) % pictures.length; wake() }
    function hide() {
        if (!visible) return
        speeds.close(); menu.close(); deleting.close()
        media.stop()
        media.source = ""            // lets go of the file
        visible = false
        rest.stop()
        closed(itemId)
    }
    function step(by) {
        const next = videos.at(place + by)
        if (place >= 0 && next.itemId !== undefined) show(next.itemId)
        else wake()
    }
    function remove(id) {
        if (id === itemId) {         // goes on to another one, which lets go of the file
            const next = videos.at(place + 1).itemId ?? videos.at(place - 1).itemId
            if (place >= 0 && next !== undefined) show(next)
            else hide()
        }
        videos.leave(id)
        hub.deleteItem(id)
    }
    function toggle() {
        if (still) { turn(1); return }
        playing ? media.pause() : media.play(); flash.say(playing ? "\ue768" : "\ue769"); wake()
    }
    function seek(seconds) {
        if (still) { turn(seconds > 0 ? 1 : -1); return }
        media.position = Math.min(media.duration, Math.max(0, media.position + seconds * 1000)); wake()
    }
    function louder(by) { muted = false; volume = Math.min(1, Math.max(0, volume + by)); wake() }
    function wake() { awake = true; if (visible) rest.restart() }

    Keys.onPressed: (event) => {
        const doThis = {
            [Qt.Key_Space]: () => toggle(), [Qt.Key_K]: () => toggle(),
            [Qt.Key_Left]: () => seek(-5), [Qt.Key_Right]: () => seek(5),
            [Qt.Key_Up]: () => step(-1), [Qt.Key_PageUp]: () => step(-1),
            [Qt.Key_Down]: () => step(1), [Qt.Key_PageDown]: () => step(1),
            [Qt.Key_Plus]: () => louder(0.1), [Qt.Key_Minus]: () => louder(-0.1),
            [Qt.Key_M]: () => { muted = !muted; wake() },
            [Qt.Key_F]: () => fullWanted(!full), [Qt.Key_F11]: () => fullWanted(!full),
            [Qt.Key_R]: () => { repeat = !repeat; wake() }, [Qt.Key_I]: () => { info = !info; wake() },
            [Qt.Key_Delete]: () => deleting.ask(video),
            [Qt.Key_Escape]: () => full ? fullWanted(false) : hide(), [Qt.Key_Backspace]: () => hide()
        }[event.key]
        if (doThis) { doThis(); event.accepted = true }
    }

    NumberAnimation { id: opening; target: player; property: "opacity"; from: 0; to: 1; duration: Theme.slow }
    // Only while the player is open, and without a call in it: Qt crashed in such a call after ten hours of this timer.
    Timer { id: rest; interval: 2600; repeat: true; onTriggered: if ((player.playing || player.still) && !bar.held && !player.info) { player.awake = false; running = false } }
    onPlayingChanged: wake()
    onInfoChanged: wake()

    MediaPlayer {
        id: media
        videoOutput: screen
        audioOutput: AudioOutput { volume: player.volume * player.volume; muted: player.muted }
        loops: player.repeat ? MediaPlayer.Infinite : 1
        onMediaStatusChanged: if (mediaStatus === MediaPlayer.EndOfMedia && !player.repeat) player.step(1)
    }

    Rectangle { anchors.fill: parent; color: "#000000" }
    Image {
        id: glow
        anchors.fill: parent
        source: player.visible ? `image://pictures/${player.itemId}` : ""
        sourceSize.width: 24
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        visible: false
    }
    MultiEffect {
        anchors.fill: parent
        source: glow
        visible: glow.status === Image.Ready
        blurEnabled: true; blur: 1; blurMax: 64; autoPaddingEnabled: false
        brightness: -0.3; saturation: 0.2
    }
    Item {
        id: stage
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; right: parent.right; rightMargin: player.info ? panel.width : 0 }
        Behavior on anchors.rightMargin { NumberAnimation { duration: Theme.slow; easing.type: Easing.OutCubic } }
        Image {   // until the first frame is there
            anchors.fill: parent
            visible: !player.broken && (player.still ? photo.status !== Image.Ready : media.position === 0)
            source: glow.source; fillMode: Image.PreserveAspectFit; asynchronous: true
        }
        VideoOutput { id: screen; anchors.fill: parent; visible: !player.broken && !player.still }
        Image {
            id: photo
            anchors.fill: parent
            source: player.visible && player.still ? player.pictures[player.picture] : ""
            fillMode: Image.PreserveAspectFit
            asynchronous: true; autoTransform: true; mipmap: true
        }

        HoverHandler {
            cursorShape: player.awake ? Qt.ArrowCursor : Qt.BlankCursor
            readonly property point spot: point.scenePosition   // point itself also changes with every frame of the video
            onSpotChanged: player.wake()
        }
        TapHandler {
            onTapped: (point, button) => {
                if (tapCount === 2) { player.toggle(); player.fullWanted(!player.full) }
                else player.toggle()
            }
        }
        TapHandler { acceptedButtons: Qt.RightButton; onTapped: { menu.video = player.video; menu.popup() } }
        WheelHandler {   // like reels: scrolling goes to the next one
            property real turned: 0
            onWheel: (event) => {
                if (pause.running) return
                turned += event.angleDelta.y
                if (Math.abs(turned) >= 120) { player.step(turned < 0 ? 1 : -1); turned = 0; pause.restart() }
            }
            property Timer pause: Timer { interval: 350 }
        }

        Rectangle {   // what just happened
            id: flash
            function say(code) { sign.text = code; fading.restart() }
            anchors.centerIn: parent
            width: 84; height: 84; radius: Theme.round; color: Theme.glass; opacity: 0
            Text { id: sign; anchors.centerIn: parent; font.family: Theme.icons; font.pixelSize: 34; color: Theme.glassInk }
            NumberAnimation { id: fading; target: flash; property: "opacity"; from: 0.9; to: 0; duration: 550; easing.type: Easing.InQuad }
        }
        Column {
            visible: player.broken
            anchors.centerIn: parent
            spacing: Theme.m
            width: Math.min(400, parent.width - 2 * Theme.xl)
            Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; font: Theme.display(Theme.large); color: Theme.glassInk
                text: hub.details.present === false ? "The file is no longer in the archive folder" : player.still ? "This picture can't be shown here" : "This video can't be played here" }
            Press { anchors.horizontalCenter: parent.horizontalCenter; text: "Open the original"; onClicked: hub.openLink(player.video.link) }
        }

        // top: back and title
        Rectangle {
            anchors { left: parent.left; right: parent.right; top: parent.top }
            height: 110
            opacity: player.awake ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: Theme.slow } }
            gradient: Gradient { GradientStop { position: 0; color: "#cc000000" } GradientStop { position: 0.55; color: "#99000000" } GradientStop { position: 1; color: "transparent" } }
            RowLayout {
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: Theme.l }
                spacing: Theme.m
                IconButton { glyph: "\ue72b"; text: "Back to the library"; keys: "Esc"; onVideo: true; side: 42; onClicked: player.hide() }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    Label { Layout.fillWidth: true; text: player.video.title || ""; strong: true; font.pixelSize: Theme.big; color: Theme.glassInk; maximumLineCount: 1; elide: Text.ElideRight }
                    CreatorName { Layout.fillWidth: true; itemId: player.itemId; text: player.video.creator || ""; color: Theme.glassSoft }
                }
            }
        }

        // left and right: the other videos
        component Edge: IconButton {
            onVideo: true; side: 56
            Rectangle { anchors.fill: parent; z: -2; radius: Theme.round; color: Theme.shade }
            anchors.verticalCenter: parent.verticalCenter
            opacity: player.awake && enabled ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: Theme.slow } }
        }
        Edge { anchors { left: parent.left; leftMargin: Theme.l } glyph: "\ue76b"; text: "Previous one"; keys: "Up"; enabled: player.place > 0; onClicked: player.step(-1) }
        Edge { anchors { right: parent.right; rightMargin: Theme.l } glyph: "\ue76c"; text: "Next one"; keys: "Down"; enabled: player.place >= 0 && player.place < videos.count - 1; onClicked: player.step(1) }

        // bottom: the controls
        Rectangle {
            id: bar
            readonly property bool held: over.hovered || seekBar.pressed || loud.pressed || speeds.visible
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: controls.implicitHeight + 2 * Theme.m
            color: Theme.glass
            opacity: player.awake ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: Theme.slow } }
            HoverHandler { id: over }
            TapHandler { gesturePolicy: TapHandler.WithinBounds }   // a click between two buttons is not a click on the video

            ColumnLayout {
                id: controls
                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: Theme.l; rightMargin: Theme.l }
                spacing: Theme.xs
                RowLayout {
                    visible: !player.still
                    spacing: Theme.m
                    component Clock: Text { font.family: Theme.head; font.pixelSize: Theme.normal; color: Theme.glassInk; Layout.minimumWidth: 36 }
                    Clock { text: Theme.clock(media.position / 1000) }
                    Range {
                        id: seekBar
                        Layout.fillWidth: true
                        onVideo: true
                        from: 0; to: Math.max(1, media.duration)
                        enabled: media.seekable
                        Accessible.name: "Position in the video"
                        bubble: (ms) => Theme.clock(ms / 1000)
                        onMoved: media.position = value
                        Binding { target: seekBar; property: "value"; value: media.position; when: !seekBar.pressed }
                    }
                    Clock { text: Theme.clock(media.duration / 1000); horizontalAlignment: Text.AlignRight }
                }
                Item {
                    Layout.fillWidth: true
                    implicitHeight: 52
                    Text {
                        visible: player.still
                        anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                        text: `${player.picture + 1} / ${player.pictures.length}`
                        font.family: Theme.head; font.pixelSize: Theme.normal; color: Theme.glassInk
                    }
                    Row {
                        visible: !player.still
                        anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                        spacing: Theme.xs
                        IconButton { glyph: player.muted || player.volume === 0 ? "\ue74f" : player.volume < 0.5 ? "\ue993" : "\ue767"; text: player.muted ? "Sound on" : "Mute"; keys: "M"; onVideo: true; onClicked: player.muted = !player.muted }
                        Range {
                            id: loud
                            anchors.verticalCenter: parent.verticalCenter
                            width: 92; onVideo: true
                            Accessible.name: "Volume"
                            bubble: (share) => `${Math.round(share * 100)}%`
                            onMoved: { player.muted = false; player.volume = value }
                            Binding { target: loud; property: "value"; value: player.muted ? 0 : player.volume; when: !loud.pressed }
                        }
                    }
                    Row {
                        anchors.centerIn: parent
                        spacing: Theme.s
                        IconButton { anchors.verticalCenter: parent.verticalCenter; side: 42; glyph: "\ue892"; text: "Previous one"; keys: "Up"; onVideo: true; enabled: player.place > 0; onClicked: player.step(-1) }
                        IconButton { visible: player.pictures.length > 1; anchors.verticalCenter: parent.verticalCenter; side: 42; main: true; glyph: "\ue76b"; text: "Previous picture"; keys: "Left"; onVideo: true; onClicked: player.turn(-1) }
                        IconButton { visible: player.pictures.length > 1; anchors.verticalCenter: parent.verticalCenter; side: 42; main: true; glyph: "\ue76c"; text: "Next picture"; keys: "Right"; onVideo: true; onClicked: player.turn(1) }
                        IconButton { visible: !player.still; side: 52; main: true; glyph: player.playing ? "\uf8ae" : "\uf5b0"; text: player.playing ? "Pause" : "Play"; keys: "Space"; onClicked: player.toggle() }
                        IconButton { anchors.verticalCenter: parent.verticalCenter; side: 42; glyph: "\ue893"; text: "Next one"; keys: "Down"; onVideo: true; enabled: player.place < videos.count - 1; onClicked: player.step(1) }
                    }
                    Row {
                        anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                        spacing: Theme.xs
                        IconButton {
                            visible: !player.still
                            glyph: "\uec4a"; text: `Speed: ${media.playbackRate}×`; onVideo: true; checked: media.playbackRate !== 1; busy: speeds.visible
                            onClicked: speeds.open()
                            CandyMenu {
                                id: speeds
                                y: -height - Theme.s
                                x: (parent.width - width) / 2
                                implicitWidth: 150
                                Repeater {
                                    model: [2, 1.5, 1.25, 1, 0.75, 0.5]
                                    Choice { required property real modelData; text: modelData === 1 ? "Normal" : `${modelData}×`; checkable: true; checked: media.playbackRate === modelData; onTriggered: media.playbackRate = modelData }
                                }
                            }
                        }
                        IconButton { visible: !player.still; glyph: player.repeat ? "\ue8ed" : "\ue8ee"; text: player.repeat ? "Repeats this video. Press to play the next one instead" : "Plays the next video. Press to repeat this one instead"; keys: "R"; onVideo: true; checked: player.repeat; onClicked: player.repeat = !player.repeat }
                        IconButton { glyph: "\ue946"; text: "About this one"; keys: "I"; onVideo: true; checked: player.info; onClicked: player.info = !player.info }
                        IconButton { glyph: player.full ? "\ue73f" : "\ue740"; text: player.full ? "Leave full screen" : "Full screen"; keys: "F"; onVideo: true; onClicked: player.fullWanted(!player.full) }
                    }
                }
            }
        }
    }

    // about this video
    Rectangle {
        id: panel
        readonly property var about: hub.details.id === player.itemId ? hub.details : ({})
        width: 330
        anchors { top: parent.top; bottom: parent.bottom }
        x: player.info ? parent.width - width : parent.width
        visible: x < parent.width
        color: Theme.back
        TapHandler { gesturePolicy: TapHandler.WithinBounds }
        Behavior on x { NumberAnimation { duration: Theme.slow; easing.type: Easing.OutCubic } }
        Flickable {
            anchors { fill: parent; margins: Theme.xl }
            contentHeight: facts.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: facts
                width: parent.width
                spacing: Theme.l
                Label { width: parent.width - 40; text: player.video.title || ""; strong: true; font.pixelSize: Theme.big; lineHeight: 1.15 }
                component Fact: Column {
                    property string name
                    property string value
                    width: facts.width
                    visible: value !== ""
                    spacing: 1
                    Label { text: parent.name; soft: true; font.pixelSize: Theme.small }
                    Label { width: parent.width; text: parent.value }
                }
                Column {
                    visible: who.text !== ""
                    width: parent.width; spacing: 1
                    Label { text: "Creator"; soft: true; font.pixelSize: Theme.small }
                    CreatorName { id: who; width: parent.width; itemId: player.itemId; text: panel.about.creator || ""; color: Theme.mainLine }
                }
                Fact { name: "Downloaded"; value: Theme.when(panel.about.finished_at) }
                Fact { name: "File"; value: panel.about.present === false ? "No longer in the archive folder" : panel.about.size ? `${Theme.megabytes(panel.about.size)}` : "" }
                Fact { name: "Note"; value: panel.about.error || "" }
                Fact { name: "Backup"; value: panel.about.backup || "" }
                Column {
                    spacing: Theme.s
                    topPadding: Theme.s
                    Press { glyph: "\ue8b7"; text: "Show in folder"; onClicked: hub.showInFolder(player.itemId) }
                    Press { glyph: "\ue774"; text: "Open the original"; onClicked: hub.openLink(player.video.link) }
                    Press { glyph: "\ue8c8"; text: "Copy link"; onClicked: hub.copyLink(player.video.link) }
                    Press { glyph: "\ue74d"; text: "Delete…"; onClicked: deleting.ask(player.video) }
                }
            }
        }
        IconButton { anchors { right: parent.right; top: parent.top; margins: Theme.l } glyph: "\ue711"; text: "Close"; keys: "I"; onClicked: player.info = false }
    }
    VideoMenu { id: menu; playable: false; onRemove: deleting.ask(video) }
    DeleteBox { id: deleting; onAgreed: (itemId) => player.remove(itemId) }
}
