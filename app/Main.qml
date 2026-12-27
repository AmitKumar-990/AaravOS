import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: win
    opacity: smokeMode ? 0 : 1
    visible: true
    width: 1200; height: 740; minimumWidth: 920; minimumHeight: 600
    title: "AaravOS"
    property bool nativeBar: Qt.application.arguments.indexOf("--native")>=0
    flags: nativeBar ? Qt.Window : Qt.Window | Qt.FramelessWindowHint
    header: Rectangle {
        height:win.nativeBar?0:38; visible:!win.nativeBar; color:"#11151a"
        Rectangle { anchors.bottom:parent.bottom;width:parent.width;height:1;color:"#6d4622" }
        MouseArea { anchors.fill:parent;onPressed:win.startSystemMove()
            onDoubleClicked:win.visibility===Window.Maximized?win.showNormal():win.showMaximized() }
        RowLayout { anchors.fill:parent;anchors.leftMargin:16;spacing:6
            Caption { text:"◉   AARAVOS     /     DESKTOP AI";font.pixelSize:12 }
            Item { Layout.fillWidth:true }
            Caption { text:info.state.toUpperCase();color:win.stateColor;font.pixelSize:11 }
            Action { text:"—";Accessible.name:"Minimize";implicitWidth:44;onClicked:win.showMinimized() }
            Action { text:"□";Accessible.name:"Maximize or restore";implicitWidth:44;onClicked:win.visibility===Window.Maximized?win.showNormal():win.showMaximized() }
            Action { text:"×";Accessible.name:"Close";implicitWidth:44;onClicked:win.close() }
        }
    }
    MouseArea {
        anchors.right:parent.right;anchors.bottom:parent.bottom;width:14;height:14;z:100
        cursorShape:Qt.SizeFDiagCursor;onPressed:win.startSystemResize(Qt.RightEdge|Qt.BottomEdge)
        Label { text:"◢";color:"#995919" }
    }
    color: "#08090B"
    property var info: ({stats:[],tasks:[],history:[],sessions:[],preview:[],state:"Idle"})
    property var chatRows:[]
    property var memoryRows:[]
    property string page: "Dashboard"
    property bool compact: !!info.collapsed
    property color amber:"#D6A263"
    property color stateColor: ({"wake":"#35C9FF","listening":"#35C9FF","speaking":"#38E6A0","transcribing":"#B68AFF","planning":"#B68AFF","executing":"#FFCE43","failed":"#FF4949","approval":"#FFBF69","paused":"#B68AFF"})[info.state] || "#FF9D26"
    palette.windowText: "#f5f5f5"; palette.text: "#f5f5f5"; palette.buttonText: "#f5f5f5"
    palette.base: "#101318"; palette.button: "#242930"; palette.highlight: "#784414"
    palette.window: "#15191e"; palette.placeholderText: "#a1a4a9"
    font.family:"Segoe UI"
    font.pixelSize:14
    component Caption: Label {
        color: "#D6A263"; font.bold: true; font.letterSpacing: 1
        textFormat: Text.PlainText
    }
    component Panel: Rectangle {
        color: "#101113"; radius: 10; border.color: "#252628"
        Layout.fillWidth: true
    }
    component Action: Button {
        id: b
        implicitHeight: 36
        background: Rectangle {
            color: b.down ? "#673917" : b.hovered || b.checked ? "#372719" : "#20252b"
            border.color: b.visualFocus || b.checked ? win.amber : "#414349"
            radius: 6
        }
    }
    Connections {
        target: backend
        function onKeySaved(provider){if(provider===service.currentText){secret.clear();confirmFree.checked=false}}
        function onUpdated(data) {
            if(JSON.stringify(chatRows)!==JSON.stringify(data.conversation))chatRows=data.conversation
            if(JSON.stringify(memoryRows)!==JSON.stringify(data.memories))memoryRows=data.memories
            win.info=data
            if(data.attachment && !share.opened)share.open()
            if(!data.attachment)share.close()
            if(data.preview.length && (!review.opened || review.key!==data.preview[0])){
                review.key=data.preview[0]
                review.open()
            }
            if(!data.preview.length) review.close()
        }
        function onNotice(message){ toast.text=message; toastTimer.restart() }
    }
    Dialog {
        id:share;modal:true;anchors.centerIn:parent;title:"Send private data via Telegram?"
        standardButtons:Dialog.Ok|Dialog.Cancel
        width:500
        Label { width:450;wrapMode:Text.Wrap;textFormat:Text.PlainText;text:(info.attachment||"")+"   →   "+(info.destination||"")+"\nCheck this file for sensitive content before sending."+(info.spoken?"\nWindows speech will read this exact text into a WAV file.\n"+info.spoken:"") }
        onAccepted:backend.act("deliver",info.destination,"")
        onRejected:backend.act("cancelTransfer","","")
    }
    Dialog {
        id: setup
        anchors.centerIn:parent; width:510; modal:true
        title:"Welcome to AaravOS"
        closePolicy:Popup.NoAutoClose
        ColumnLayout {
            anchors.fill:parent
            Caption { text:"PRIVATE STORAGE" }
            Label { Layout.fillWidth:true;wrapMode:Text.Wrap;text:info.root||"";textFormat:Text.PlainText }
            Label { Layout.fillWidth:true;wrapMode:Text.Wrap
                text:"Messages and task inputs stay in a local, unencrypted database. Review each operation. Cloud chat may send the displayed context to every approved provider. Only connect unbilled accounts. Never enter secrets in chat." }
            RowLayout {
                Action { text:"Continue locally";onClicked:{setup.close();backend.act("setup","","")} }
                Action { text:"Configure access";onClicked:{setup.close();page="Settings";backend.act("setup","","")} }
            }
        }
    }
    Dialog {
        id: review
        property string key
        onKeyChanged:exactReview.checked=false
        anchors.centerIn: parent; width: Math.min(win.width-100,680)
        modal: true; closePolicy: Popup.NoAutoClose
        height:Math.min(win.height-40,info.preview[2]==="launch"?395:info.rememberScope?550:410)
        title: "Review exact operation   /   expires in 2 minutes"
        background: Rectangle { color:"#15191E"; border.color:win.amber; radius:10 }
        ColumnLayout {
            anchors.fill: parent
            Caption { text: info.preview[2]==="chat" ? "SEND TO LISTED CLOUD PROVIDERS" : info.preview[2]==="calculator-test"?"RUN PROJECT JAVASCRIPT IN OFFLINE EDGE":info.preview[2]==="trash"?"MOVE TO AARAVOS RECOVERY":info.preview[2]==="reading-tab"?"CONTROL REVIEWED READING TAB":info.preview[2]==="public-site"?"OPEN WEBSITE IN YOUR DEFAULT BROWSER":info.preview[2]==="web-search"?"READ PYTHON TUTORIAL INDEX FROM DOCS.PYTHON.ORG":info.preview[2]==="research"?"SEND TO WIKIPEDIA":info.preview[2]==="browse"?"OPEN PUBLIC LINKS AND SAVE EXTRACT":info.preview[2]==="send-mail"?"SEND EXTERNAL EMAIL NOW":info.preview[2]==="inbox"?"READ PRIVATE GMAIL INTO CHAT":"LOCAL OPERATION" }
            ScrollView {
                Layout.fillWidth:true; Layout.fillHeight:true
                TextArea {
                    readOnly:true; wrapMode:TextEdit.Wrap; textFormat:TextEdit.PlainText
                    text:info.preview.length?("Session  •  "+info.preview[1]+"\n\n"+(info.reviewSummary&&!exactReview.checked?info.reviewSummary:"Action  •  "+info.preview[2]+"\n"+info.preview.slice(3).join("\n"))):""
                }
            }
            CheckBox {id:exactReview;objectName:"exactReview";visible:!!info.reviewSummary;text:"Inspect exact request and shared history"}
            Label {
                visible:!!info.rememberScope;Layout.fillWidth:true;wrapMode:Text.Wrap;textFormat:Text.PlainText;color:"#ffcc88"
                text:"Scope: "+(info.rememberScope||"").slice(0,500)
            }
            RowLayout {
                visible:!!info.rememberScope
                Action { text:"Allow for this session"; onClicked:backend.act("approve",review.key,"session") }
                Action { text:info.preview[2]==="chat"?"Always allow this chat scope":"Always allow this scope"; onClicked:backend.act("approve",review.key,"always") }
            }
            Action { visible:!!info.folderScope; Layout.fillWidth:true;text:"Always allow "+(info.folderScope||"")
                onClicked:backend.act("approve",review.key,"folder") }
            RowLayout {
                Action { text:"Deny"; onClicked:backend.act("deny","","") }
                Action { text:"Pause"; onClicked:backend.act("toggle",review.key,"") }
                Action { text:"Approve once"; onClicked:backend.act("approve",review.key,"") }
                Action { text:"STOP ALL"; onClicked:backend.act("stop","","") }
            }
        }
    }
    RowLayout {
        anchors.fill: parent; anchors.margins:14; spacing:14
        Panel {
            property real railWidth:compact?62:212
            Behavior on railWidth {NumberAnimation{duration:150}}
            Layout.preferredWidth:railWidth; Layout.fillWidth:false; Layout.fillHeight:true
            ColumnLayout {
                anchors.fill:parent; anchors.margins:10
                Action { text: compact?"☰":"☰    A A R A V O S"; Layout.fillWidth:true; objectName:"sidebarToggle";onClicked:backend.act("sidebar",compact?"0":"1","") }
                ListView {
                    Layout.fillHeight:true;Layout.fillWidth:true;clip:true;spacing:4
                    model:["Dashboard","Chat","Coding Agent","File Manager","App Launcher","Research","Telegram","Activity","Memory","Settings"]
                    delegate:Action {
                        required property string modelData
                        height:Math.max(36,ListView.view.height/14-4)
                        background:Rectangle{
                            color:parent.checked?"#59381c":parent.hovered?"#292e32":"transparent"
                            Rectangle{height:1;width:parent.width;color:"#32383d";anchors.bottom:parent.bottom}
                            Rectangle{visible:page===modelData;width:3;height:parent.height;color:"#ffb354"}
                        }
                        width:ListView.view.width; checked:page===modelData
                        required property int index
                        property string glyph:["\u25c8","\u2637","\u2318","\u25a4","\u229e","\u25ce","\u27a4","\u25a5","\u2261","\u2699"][index]
                        text: compact?glyph:glyph+"    "+modelData.replace("&","&&")
                        contentItem:RowLayout {
                            Label {text:glyph;color:"#ffc484";font.pixelSize:19;Layout.preferredWidth:28;horizontalAlignment:Text.AlignHCenter}
                            Label {visible:!compact;text:modelData==="Chat"?"Conversation History":modelData;textFormat:Text.PlainText;Layout.fillWidth:true;color:"#fffaf4"}
                        }
                        Accessible.name:modelData
                        ToolTip.visible:hovered; ToolTip.text:modelData
                        onClicked:page=modelData
                    }
                }
                Action {objectName:"stopAll";text:compact?"STOP":"STOP ALL";Layout.fillWidth:true;onClicked:backend.act("stop","","")
                    background:Rectangle{radius:7;color:"#a52e33"}
                    ToolTip.visible:hovered;ToolTip.text:"Emergency stop (Ctrl+Alt+Esc)"
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth:true; Layout.fillHeight:true; spacing:12
            ColumnLayout {
                visible:page==="Dashboard";Layout.fillWidth:true;Layout.fillHeight:true;spacing:12
                RowLayout {
                    Layout.fillWidth:true
                    Caption{text:"A A R A V O S";font.pixelSize:19}
                    Item{Layout.fillWidth:true}
                    Label{id:clock;color:"#a3a4ac"}
                    Timer{interval:10000;running:page==="Dashboard";triggeredOnStart:true;repeat:true;onTriggered:clock.text=Qt.formatDateTime(new Date(),"ddd, dd MMM     HH:mm")}
                }
                Item {
                    Layout.fillWidth:true;Layout.fillHeight:true
                    Reactor {
                        anchors.centerIn:parent
                        width:Math.max(1,Math.min(480,parent.width,parent.height));height:width
                        opacity:info.enabled?0.86:0.48
                        fps:speed.value
                        running:!!info.enabled && win.visible && win.visibility!==Window.Minimized && (win.active||smokeMode)
                        ink:win.stateColor
                    }
                }
                Caption {Layout.alignment:Qt.AlignHCenter;font.pixelSize:19;text:info.state==="wake"?"Waiting for Aarav":info.state}
                RowLayout {
                    Layout.alignment:Qt.AlignHCenter
                    Action {objectName:"startButton";visible:!info.enabled;text:"START";implicitWidth:178;implicitHeight:46
                        palette.buttonText:"#15100a";font.bold:true
                        background:Rectangle{radius:9;color:"#D6A263"}
                        onClicked:backend.act("start","","")}
                    Action {visible:!!info.enabled;text:info.muted?"Unmute":"Mute";onClicked:backend.act("mute","","")}
                    Action {visible:!!info.enabled;enabled:!info.muted;text:info.state==="listening"?"Finish":"Push to talk";onClicked:backend.act(info.state==="listening"?"finishVoice":"talk","","")}
                    Action {visible:info.state==="speaking";text:"Stop speaking";onClicked:backend.act("interrupt","","")}
                }
                Label {Layout.fillWidth:true;horizontalAlignment:Text.AlignHCenter;wrapMode:Text.Wrap;color:"#a5a6ab";text:(info.muted?"Mic off":"Mic enabled")+"     /     "+(info.provider||"Local")+"     /     Telegram "+(info.botStatus||"off")}
                Label {Layout.fillWidth:true;horizontalAlignment:Text.AlignHCenter;textFormat:Text.PlainText;wrapMode:Text.Wrap;maximumLineCount:3;elide:Text.ElideRight
                    text:info.enabled && chatRows.length?(chatRows[chatRows.length-1].summary||chatRows[chatRows.length-1].body):info.locked?"Stopped. Press START to reactivate.":"Press START to enable local wake listening."}
            }
            RowLayout {
                visible:page!=="Dashboard"
                Caption{text:page==="Chat"?"HISTORY":page.toUpperCase();font.pixelSize:18}
                ComboBox { model:info.sessions;currentIndex:info.sessions.indexOf(info.session);onActivated:{backend.act("session",currentText,"")} }
                Action{text:"+ New";onClicked:newChat.open()}
                TextField{visible:page==="Chat";Layout.fillWidth:true;placeholderText:"Search conversation";onTextEdited:backend.act("filter",text,"")}
                Item{visible:page!=="Chat";Layout.fillWidth:true}
                Dialog{id:newChat;parent:Overlay.overlay;anchors.centerIn:parent;modal:true;title:"Open or create conversation";standardButtons:Dialog.Ok|Dialog.Cancel
                    TextField{id:newName;placeholderText:"Conversation title";maximumLength:48}
                    onAccepted:{backend.act("session",newName.text,"");newName.clear()}}
            }
            RowLayout {
                visible:page==="Memory"
                ComboBox {id:category;model:["All memories","Preferences","Projects","Summaries","Reminders","Conversation"]}
                TextField {placeholderText:"Find a memory";Layout.fillWidth:true;onTextEdited:backend.act("filter",text,"")}
                Action {text:"Export";onClicked:backend.act("export","","")}
                Action {text:"Forget session";onClicked:erase.open()}
            }
            RowLayout {
                visible:page==="Memory"
                TextField { id:pin;placeholderText:"Remember a project decision or personal preference";Layout.fillWidth:true;maximumLength:350 }
                Action { text:"Project";enabled:pin.text.trim().length>0;onClicked:{backend.act("pin-project",pin.text,"");pin.clear()} }
                Action { text:"Preference";enabled:pin.text.trim().length>0;onClicked:{backend.act("preference",pin.text,"");pin.clear()} }
                Action { text:"Digest";onClicked:backend.act("digest","","") }
            }
            Dialog {
                id:editMemory; modal:true; title:"Edit saved text • clear to delete"
                property string mid
                standardButtons:Dialog.Save|Dialog.Cancel
                TextArea { id:revision;implicitWidth:360;implicitHeight:150;wrapMode:TextEdit.Wrap }
                onAccepted:backend.act("revise",revision.text,mid)
            }
            Dialog {
                id:erase; modal:true; title:"Delete history and tasks? Type session name"
                standardButtons:Dialog.Ok|Dialog.Cancel
                TextField { id:confirm }
                onAccepted:{backend.act("forget",confirm.text,"");confirm.clear()}
            }
            ListView {
                id:thread;objectName:"conversation";visible:page==="Chat"||page==="Memory"
                Layout.fillWidth:true;Layout.fillHeight:true;clip:true;spacing:14
                property bool follow:true
                onMovementEnded:follow=atYEnd
                onCountChanged:if(follow)Qt.callLater(positionViewAtEnd)
                model:page==="Chat"?win.chatRows:page==="Memory"?win.memoryRows.filter(r=>category.currentIndex===0||["","preference","project","extracts","reminder","user assistant"][category.currentIndex].split(" ").includes(r.role)):[]
                ScrollBar.vertical:ScrollBar{}
                Column {visible:thread.count===0;anchors.centerIn:parent;spacing:12
                    Caption {anchors.horizontalCenter:parent.horizontalCenter;text:page==="Chat"?"◉   A A R A V":"◇   MEMORY";font.pixelSize:26}
                    Label {text:page==="Chat"?"Start a conversation or describe a task.":"No matching memories in this conversation.";color:"#b4b9bf"}
                }
                delegate:Rectangle {
                    id:card;required property var modelData
                    property bool mine:modelData.role==="user" && page==="Chat"
                    property bool assistant:modelData.role==="assistant" || !!modelData.summary
                    property bool expanded:false
                    property bool operation:modelData.role==="workspace"
                    property bool retryable:["failed","provider_wait","paused","offline","interrupted"].includes(modelData.state)
                    width:Math.min(ListView.view.width-18,page==="Memory"?780:mine?Math.max(285,Math.min(660,bubble.implicitWidth+42)):760)
                    transform: Translate { x:card.mine?Math.max(0,thread.width-card.width-14):2 }
                    height:cardBody.implicitHeight+26;radius:15
                    color:mine?"#37271b":operation?"#101d1b":"#14191f";border.color:mine?"#845626":operation?"#365c50":"#303840"
                    ColumnLayout {
                        id:cardBody;x:16;y:12;width:parent.width-32;spacing:7
                        RowLayout {
                            Caption {font.pixelSize:11;text:({"user":"YOU","assistant":"◉   AARAV","workspace":"◇   ACTION","project":"PROJECT DECISION","preference":"YOUR PREFERENCE","extracts":"LOCAL DIGEST","reminder":"REMINDER"})[modelData.role]||"MEMORY"}
                            Label {text:modelData.clock||"";color:"#a8afb6";font.pixelSize:11}
                            Item {Layout.fillWidth:true}
                            ToolButton {visible:!!modelData.summary;text:card.expanded?"Hide evidence":"Evidence";onClicked:card.expanded=!card.expanded}
                            ToolButton {text:"Copy";onClicked:{bubble.selectAll();bubble.copy();bubble.deselect()}}
                            ToolButton {visible:page==="Memory";text:"Edit";onClicked:{revision.text=modelData.body;editMemory.mid=String(modelData.rowid);editMemory.open()}}
                            ToolButton {visible:assistant&&!info.muted;text:"Read";onClicked:backend.act("speak",modelData.summary||modelData.body,String(speechRate.value))}
                        }
                        TextEdit {
                            id:bubble;Layout.fillWidth:true;color:"#f0f2f5";font.pixelSize:15
                            readOnly:true;selectByMouse:true;wrapMode:TextEdit.Wrap;textFormat:TextEdit.PlainText
                            text:modelData.summary || modelData.body
                        }
                        Label {visible:card.expanded;Layout.fillWidth:true;wrapMode:Text.Wrap;textFormat:Text.PlainText;text:modelData.body;color:"#a0c9bb"}
                        Repeater {
                            model: card.operation ? (card.modelData.sources || []) : []
                            delegate: Button {
                                required property string modelData
                                Layout.fillWidth:true
                                text:"Review source  ↗  "+modelData
                                contentItem: Label {text:parent.text;textFormat:Text.PlainText;elide:Text.ElideRight;color:"#ffbf77"}
                                onClicked: backend.act("browse",modelData,"")
                            }
                        }
                        Label {visible:mine && !!modelData.state && modelData.state!=="completed";Layout.fillWidth:true;wrapMode:Text.Wrap;textFormat:Text.PlainText;color:"#ffbf77"
                            text:card.retryable?(modelData.result||"Review in Activity"):modelData.state==="cancelled"?"Cancelled":modelData.state||""}
                    }
                }
            }
            Action {visible:page==="Chat"&&!thread.atYEnd;text:"↓ Latest";Layout.alignment:Qt.AlignHCenter;onClicked:{thread.follow=true;thread.positionViewAtEnd()}}
            RowLayout{visible:page==="Activity"
                Action{text:"Capture";onClicked:backend.act("capture","","")}
                Action{text:"Review";enabled:!!info.image;onClicked:screenReview.open()}
                Dialog{id:screenReview;parent:Overlay.overlay;modal:true;anchors.centerIn:parent;width:win.width*0.75;height:win.height*0.75;title:"Local screen capture"
                    ColumnLayout{anchors.fill:parent
                        Image{source:info.image?"data:image/png;base64,"+info.image:"";cache:false;Layout.fillWidth:true;Layout.fillHeight:true;fillMode:Image.PreserveAspectFit}
                        Action{text:"Clear";onClicked:{backend.act("clearCapture","","");screenReview.close()}}
                    }
                }
                Action{text:"Diagnostics";onClicked:diagnostics.open()}
                Action{text:"Timings";onClicked:timingView.open()}
                Label{text:"CPU "+(info.stats[0]||0)+"%     RAM "+(info.stats[1]||0)+"%"}
            }
            ScrollView {visible:page==="Activity"&&details.checked;Layout.fillWidth:true;Layout.preferredHeight:110
                TextArea{readOnly:true;selectByMouse:true;textFormat:TextEdit.PlainText;text:(info.activityRecords||[]).map(r=>r.role+"  /  "+r.body).join("\n")}}
            CheckBox{id:details;visible:page==="Activity";text:"Show technical records"}
            ScrollView {
                visible:page==="Activity" && !!info.terminal;Layout.fillWidth:true; Layout.preferredHeight:110
                TextArea { text:info.terminal||"";readOnly:true;selectByMouse:true;textFormat:TextEdit.PlainText;font.family:"Consolas" }
            }
            ListView {
                visible:page==="Activity"; Layout.fillWidth:true;Layout.preferredHeight:110;clip:true
                model:info.recent||[]
                delegate:Label { required property var modelData; height:23
                    text:modelData.clock+"     "+modelData.action+"    /    "+modelData.state }
            }
            ListView {
                visible:page==="Activity"; Layout.fillWidth:true;Layout.fillHeight:true;clip:true;spacing:8
                model:info.tasks
                delegate:Column {
                    required property var modelData
                    width:ListView.view.width
                    Caption { text:modelData.session+" / "+modelData.agent+" / "+modelData.action+" / "+modelData.state }
                    Label {visible:!!modelData.level;text:(modelData.level||"")+"   /   "+(modelData.method||"");color:"#edbf83"}
                    Action { visible:modelData.state==="waiting";text:"Queue remaining steps for review";onClicked:backend.act("start-plan",modelData.id,"") }
                    Action { visible:modelData.state==="failed" && modelData.action==="chat" && modelData.result.startsWith("Stopped at step");text:"Review diagnostic replan";onClicked:backend.act("replan",modelData.id,"") }
                    Action { visible:modelData.state==="failed" && ["test","check","test-installed"].includes(modelData.action);text:"Read source and review repair request";onClicked:backend.act("repair",modelData.id,"") }
                    Label { width:parent.width;wrapMode:Text.Wrap;textFormat:Text.PlainText;text:modelData.result }
                    Action { visible:["queued","paused","interrupted","offline","provider_wait"].includes(modelData.state)
                        text:["queued","offline"].includes(modelData.state)?"Pause":"Resume for review"
                        onClicked:backend.act(modelData.state==="provider_wait"?"retry":"toggle",modelData.id,"") }
                }
            }
            ColumnLayout {
                visible:["File Manager","Coding Agent"].includes(page)
                Layout.fillHeight:true;Layout.fillWidth:true
                Caption { text:"PRIVATE WORKSPACE" }
                TextField { id:file;Layout.fillWidth:true;placeholderText:"Filename or search substring" }
                Action { visible:page==="File Manager"; text:"Generate PDF / Word / Excel / slides";onClicked:backend.act("document",file.text+"\n"+body.text,"") }
                RowLayout {
                    visible:page==="File Manager"
                    ComboBox { id:fileOp;model:["find","duplicates","summary","copy","move","archive","extract","convert"] }
                    Action { text:"Review "+fileOp.currentText; onClicked:backend.act(fileOp.currentText,file.text+(fileOp.currentIndex>=3?"\n"+body.text:""),"") }
                }
                ScrollView {  Layout.fillWidth:true;Layout.fillHeight:true
                    TextArea { id:body;placeholderText:"New file contents";wrapMode:TextEdit.Wrap } }
                RowLayout {
                    Action { text:"Create";onClicked:backend.act("create",file.text+"\n"+body.text,"") }
                    Action { visible:page==="File Manager";text:"Search";onClicked:backend.act("search",file.text,"") }
                    Action { visible:page==="File Manager";text:"Preview";onClicked:backend.act("preview",file.text,"") }
                    ComboBox { id:operation;visible:page==="Coding Agent";model:["inspect","read","edit","check","test","project","outline","install-pins","test-installed","restore","git-init","git-status","open-code","open-antigravity"] }
                    Action { visible:page==="Coding Agent";text:"Review";onClicked:backend.act(operation.currentText,file.text+(["project","edit","install-pins"].includes(operation.currentText)?"\n"+body.text:""),"") }
                }
            }
            ColumnLayout {
                visible:page==="Telegram";Layout.fillHeight:true;Layout.fillWidth:true
                Caption { text:"TELEGRAM   /   "+(info.botStatus||"") }
                Label { Layout.fillWidth:true;wrapMode:Text.Wrap;text:"Only connect your private chat. The owner receives request context, replies and task status. Selected actions accept a one-time approval code. File transfers require local confirmation." }
                TextField { id:ownerId;Layout.fillWidth:true;placeholderText:"Owner user and private chat ID";validator:RegularExpressionValidator {regularExpression:/[1-9][0-9]{0,15}/} }
                TextField { id:botKey;Layout.fillWidth:true;placeholderText:"Bot token or leave blank for saved token";echoMode:TextInput.Password }
                CheckBox { id:permitBot;text:"Share this session with the specified ID" }
                RowLayout {
                    Action { text:"Connect";enabled:permitBot.checked && ownerId.acceptableInput;onClicked:{backend.act("connect",botKey.text,ownerId.text);botKey.clear();permitBot.checked=false} }
                    Action { text:"Disconnect";onClicked:backend.act("disconnect","","") }
                    Action { text:"Remove key";onClicked:backend.act("revokeBot","","") }
                }
                RowLayout {
                    visible:!!info.destination
                    TextField { id:shareFile;placeholderText:"Workspace document";Layout.fillWidth:true }
                    Action { text:"Send file…";onClicked:backend.act("transfer",shareFile.text,"") }
                    Action { text:"Send capture…";enabled:!!info.image;onClicked:backend.act("transfer","capture","") }
                }
                Item { Layout.fillHeight:true }
            }
            ColumnLayout {
                visible:page==="Research";Layout.fillHeight:true;Layout.fillWidth:true
                Caption { text:"WIKIPEDIA   /   PUBLIC SEARCH" }
                Label { Layout.fillWidth:true;wrapMode:Text.Wrap;text:"Edge • reviewed public documentation. Supported hosts include en.wikipedia.org, docs.python.org and developer.mozilla.org." }
                Label {text:"Ask Aarav to search by voice. Review sources in Conversation History."}
                ListView {
                    Layout.fillWidth:true;Layout.fillHeight:true;clip:true;spacing:6
                    model:page!=="Research"?[]:win.chatRows.filter(r=>r.sources && r.sources.length).reverse()
                    delegate:ColumnLayout {
                        required property var modelData
                        width:ListView.view.width
                        Label {Layout.fillWidth:true;wrapMode:Text.Wrap;textFormat:Text.PlainText;text:modelData.summary||modelData.body}
                        Repeater {model:modelData.sources
                            Action {required property string modelData;Layout.fillWidth:true;text:"Review source    "+modelData;onClicked:backend.act("browse",modelData,"")}
                        }
                    }
                }

            }
            ColumnLayout {
                visible:page==="App Launcher";Layout.fillHeight:true;Layout.fillWidth:true
                Caption { text:"OPEN APPLICATION" }
                RowLayout {
                    Action { text:"List windows";onClicked:backend.act("windows","","") }
                    ComboBox { id:target;model:info.targets||[];Layout.fillWidth:true;Layout.preferredWidth:180 }
                }
                RowLayout {
                    ComboBox { id:winOp;model:["focus","maximize","minimize","restore","resize-960x640","center-pointer","inspect-controls","accessibility","focus-field","fill-field","invoke-button"] }
                    Action { text:"Review window";enabled:target.currentText.length>0;onClicked:backend.act("window",winOp.currentText+"\n"+target.currentText+(fieldId.visible?"\n"+fieldId.text:"")+(fieldText.visible?"\n"+fieldText.text:""),"") }
                }
                Label { text:"IDEs open the private workspace. Review trust prompts." }
                RowLayout {
                    Action { text:"Volume −5%";onClicked:backend.act("volume","-5","") }
                    Action { text:"Check volume";onClicked:backend.act("volume","0","") }
                    Action { text:"Volume +5%";onClicked:backend.act("volume","+5","") }
                }
                ListView {
                    Layout.fillWidth:true;Layout.fillHeight:true;clip:true;spacing:4;model:info.apps||[]
                    delegate:Action { required property string modelData; text:modelData; width:ListView.view.width
                        onClicked:backend.act("launch",modelData,"") }
                }
            }
            Dialog {
                id:security;objectName:"securityDialog"; anchors.centerIn:parent;parent:Overlay.overlay;modal:true
                title:"Permissions and Security";width:Math.min(740,win.width-60);height:Math.min(600,win.height-60)
                standardButtons:Dialog.Close
                background:Rectangle{color:"#10151b";border.color:"#c28035";radius:10}
                ColumnLayout {
                    anchors.fill:parent
                    RowLayout {
                        Caption{text:"MODE"}
                        ComboBox { model:["Strict","Smart","Autonomous"];currentIndex:model.indexOf(info.policy?.mode||"Smart")
                            onActivated:backend.act("mode",currentText,"") }
                        Label{Layout.fillWidth:true;text:info.policy?.mode==="Autonomous"?"Budget left: "+info.policy.remaining+" operations":""}
                        Action{text:"Reset permissions";onClicked:resetPolicy.open()}
                    }
                    Label { Layout.fillWidth:true;wrapMode:Text.Wrap;textFormat:Text.PlainText
                        text:(info.policy?.mode==="Strict"?"Review every queued operation.":info.policy?.mode==="Autonomous"?"Start plans within the 12-operation automatic budget. Other steps require approval.":"Remembered low-risk operations run automatically. Review multi-step plans before starting.")+
                        "\nOnly local approvals grant access. Session grants expire on exit, mode change or Stop All. Grants are mode-specific.\nWorkspace: "+(info.root||"")+"/workspace" }
                    Caption{text:"TRUSTED APPLICATIONS, TOOLS AND CLOUD CONSENT"}
                    ListView {
                        Layout.fillHeight:true;Layout.fillWidth:true;clip:true;spacing:8
                        model:info.policy?.grants||[]
                        Label{visible:parent.count===0;text:"No saved permissions. Choose a scope during review.";color:"#adb7bf"}
                        delegate:RowLayout{
                            required property var modelData
                            width:ListView.view.width
                            Label{Layout.fillWidth:true;textFormat:Text.PlainText;wrapMode:Text.Wrap
                                text:modelData.mode+" / "+modelData.session+" / "+modelData.duration+" / "+modelData.action+"\n"+modelData.detail}
                            Action{text:"Revoke";onClicked:backend.act("revoke",modelData.id,"")}
                        }
                    }
                    Caption{text:"PERMISSION HISTORY"}
                    ListView {
                        Layout.preferredHeight:110;Layout.fillWidth:true;clip:true;model:info.policy?.history||[]
                        delegate:Label{required property var modelData;height:24;textFormat:Text.PlainText
                            text:modelData.stamp+"   "+modelData.action+"   "+modelData.decision+"   "+modelData.ref}
                    }
                    TextField {id:preferred;Layout.fillWidth:true;placeholderText:"Preferred name, language and reply style for this session";maximumLength:350}
                    Action{text:"Save preference";enabled:preferred.text.trim().length>0;onClicked:{backend.act("preference",preferred.text,"");preferred.clear()}}
                }
            }
            Dialog{id:resetPolicy;parent:Overlay.overlay;anchors.centerIn:parent;modal:true;title:"Clear all saved grants and return to Smart?"
                standardButtons:Dialog.Ok|Dialog.Cancel;onAccepted:backend.act("reset","","")}
            ColumnLayout {
                visible:page==="Settings";Layout.fillHeight:true;Layout.fillWidth:true
                Action { objectName:"securityButton";text:"Permissions and Security    /    "+(info.policy?.mode||"Smart");palette.buttonText:"#ffc07c";onClicked:security.open() }
                RowLayout {
                    ComboBox { id:service; model:["openrouter","groq","gemini","elevenlabs"];onActivated:{confirmFree.checked=false;secret.clear()} }
                    CheckBox { id:confirmFree;text:"Unbilled free account" }
                }
                TextField { id:secret;objectName:"vaultInput";Layout.fillWidth:true;placeholderText:"API key";echoMode:TextInput.Password }
                RowLayout {
                    Action { text:"Save to Windows vault";enabled:secret.length>0 && confirmFree.checked;onClicked:backend.act("key",secret.text,service.currentText) }
                    Action { text:"Refresh";onClicked:backend.act("refresh-vault","","") }
                    Action { text:"Revoke locally";onClicked:revoke.open() }
                    Dialog { id:revoke;modal:true;parent:Overlay.overlay;anchors.centerIn:parent
                        title:"Remove "+service.currentText+" key for this Windows user?"
                        standardButtons:Dialog.Ok|Dialog.Cancel
                        onAccepted:backend.act("revoke-key","",service.currentText)
                    }
                }
                RowLayout {
                    Label{text:"Recognition"}
                    ComboBox {model:["Windows English","Groq audio / Auto","Groq audio / English","Groq audio / Hindi"]
                        currentIndex:Math.max(0,["windows","auto","en","hi"].indexOf(info.recognition))
                        onActivated:{backend.act("recognition",["windows","auto","en","hi"][currentIndex],"");currentIndex=Qt.binding(()=>Math.max(0,["windows","auto","en","hi"].indexOf(win.info.recognition)))}
                    }
                    ComboBox{Layout.fillWidth:true;model:info.inputs||[];currentIndex:(info.inputIds||[]).indexOf(info.mic);onActivated:backend.act("mic",String(info.inputIds[currentIndex]),"")
                        ToolTip.visible:hovered;ToolTip.text:"Command microphone. Wake detection uses Windows default."}
                }
                RowLayout{
                    ComboBox{Layout.fillWidth:true;model:info.voices||[];currentIndex:model.indexOf(info.speaker);onActivated:backend.act("speaker",currentText,"")}
                    Action{text:info.neural?"Disable neural":"Neural voice...";onClicked:info.neural?backend.act("neural","",""):neuralReview.open()}
                    Dialog{id:neuralReview;parent:Overlay.overlay;anchors.centerIn:parent;modal:true;width:460;title:"Optional ElevenLabs voice"
                        standardButtons:Dialog.Ok|Dialog.Cancel
                        ColumnLayout{width:410
                            Label{Layout.fillWidth:true;wrapMode:Text.Wrap;text:"Until STOP ALL or exit, send spoken replies, reminders and previews to ElevenLabs. They may include private text. Use only a free account with paid usage disabled. Save the key above first."}
                            TextField{id:voiceId;Layout.fillWidth:true;placeholderText:"ElevenLabs voice ID"}
                        }
                        onAccepted:backend.act("neural",voiceId.text.trim(),"consent")
                    }
                }
                RowLayout{
                    Label{text:"Speech volume"}
                    Slider{from:0;to:100;value:info.speechVolume??85;onMoved:backend.act("speechVolume",String(Math.round(value)),"")}
                    Action{text:"Preview voice";enabled:!!info.enabled;onClicked:backend.act("previewSpeech","","")}
                }
                Caption { text:"MOTION   /   "+(speed.value===30?"BALANCED   /   ":"")+speed.value+" FPS" }
                RowLayout {
                    Label{text:"Speech rate"}
                    SpinBox{id:speechRate;from:-5;to:5;value:info.rate||0;onValueModified:backend.act("voiceRate",String(value),"")}
                    Label{text:"Follow-up seconds"}
                    SpinBox{from:5;to:120;value:info.timeout||30;onValueModified:backend.act("voiceTimeout",String(value),"")}
                }
                Slider { id:speed;objectName:"motion";from:0;to:30;value:15;stepSize:5;snapMode:Slider.SnapAlways }
                Label { Layout.fillWidth:true;wrapMode:Text.Wrap;text:info.root||"";textFormat:Text.PlainText }
                ScrollView {
                    Layout.fillWidth:true;Layout.fillHeight:true;clip:true
                    GridLayout {
                    columns:2
                    ComboBox {id:policyView;Layout.columnSpan:2;model:["Tools","Specialist agents","Cloud providers"]}
                    Repeater {
                        model:[info.tools,info.agents,info.providers][policyView.currentIndex]||[]
                        CheckBox { required property var modelData
                            text:modelData.name;checked:modelData.enabled && !modelData.blocked;enabled:!modelData.blocked
                            nextCheckState:function(){return checkState}
                            onClicked:backend.act("permission",modelData.name,checked?"disable":"enable")
                        }
                    }
                }
                    }
            }
            Row {
                visible:info.state==="listening"; Layout.alignment:Qt.AlignHCenter; spacing:4;Layout.preferredHeight:32
                Repeater { model:info.levels||[]; Rectangle { required property real modelData; width:4;height:2+modelData*30;y:16-height/2;color:"#35C9FF";radius:2 } }
            }
            Label {visible:info.state==="planning";Layout.fillWidth:true;wrapMode:Text.Wrap;maximumLineCount:4;textFormat:Text.PlainText;text:info.stream?(info.plainStream?info.stream.slice(-420):"◉  Aarav is preparing a plan…"):"◉  Waiting for the provider…";color:"#ffcb87"}
            Label { id:toast;visible:text.length>0;Layout.fillWidth:true;wrapMode:Text.Wrap;color:"#D6A263";textFormat:Text.PlainText
                Timer { id:toastTimer;interval:6500;onTriggered:toast.text="" } }
            Dialog { id:timingView;modal:true;parent:Overlay.overlay;anchors.centerIn:parent;width:500;title:"Local timings · last 128 tasks";standardButtons:Dialog.Close
                Label {width:460;wrapMode:Text.Wrap;textFormat:Text.PlainText;text:info.timings||"Send a request to collect timings."}
            }
            Dialog{id:diagnostics;modal:true;parent:Overlay.overlay;anchors.centerIn:parent;width:490;title:"Diagnostics  ·  "+(info.build||"");standardButtons:Dialog.Close
                Label{width:450;wrapMode:Text.Wrap;textFormat:Text.PlainText;text:(info.model||"")+"\n"+(info.diagnostics||[]).map(d=>d.provider+" • "+d.status+"\n"+d.model+"   /   "+(d.latency_ms||0)+" ms   /   "+(d.failures||0)+" failures\nCooldown "+d.cooldown+"s   /   Tokens "+(d.tokens??"unknown")).join("\n\n")}}
        }
    }
}
