import QtQuick

Item {
    id: ring
    property color ink: "#ff9d26"
    property int fps: 15
    property bool running: true
    property real phase: 0
    property real orbitPhase: 0
    property double previous: 0
    property double lastOrbit: 0
    Timer {
        interval: Math.round(1000/Math.max(1,ring.fps))
        running: ring.running && ring.visible && ring.fps > 0
        repeat: true
        onRunningChanged: ring.previous=0
        onTriggered: {
            const now=Date.now()
            const elapsed=ring.previous?Math.min(200,Math.max(0,now-ring.previous)):interval
            ring.previous=now
            ring.phase=(ring.phase+elapsed*.011)%1800
            // The inner vortex stays smooth while the large cached rims move at a lower cadence.
            if(now-ring.lastOrbit>=85 || now<ring.lastOrbit) {
                ring.orbitPhase=ring.phase
                ring.lastOrbit=now
            }
        }
    }
    objectName: "reactor"
    Rectangle {
        objectName:"pulse"
        anchors.centerIn:parent
        width:parent.width*.115;height:width;radius:width/2
        color:"#fff4c9";z:2;opacity:.14+.12*Math.sin(ring.phase*.25)
    }
    // Paint the optical layers once per size or state change. Rotate cached textures.
    Repeater {
        model: 4
        Canvas {
            id: lens
            required property int index
            anchors.centerIn:parent
            width:parent.width*(index===3?.56:1);height:width
            rotation: index===3?ring.phase*2:index===0?0:ring.orbitPhase*(index===1?1:-1.6)
            Connections { target:ring; function onInkChanged(){lens.requestPaint()} }
            onPaint: {
                const c=getContext("2d"), tau=2*Math.PI, gold=ring.ink
                let scale=width/(index===3?280:500)
                c.reset(); c.translate(width/2,height/2); c.scale(scale,scale)
                let seed=865+index
                function random(){seed=seed*16807%2147483647;return seed/2147483647}
                function arc(r,a,b,w,alpha){
                    c.globalAlpha=alpha;c.lineWidth=w;c.beginPath();c.arc(0,0,r,a,b);c.stroke()
                }
                c.strokeStyle=gold
                if(index===0){
                    let g=c.createRadialGradient(0,0,0,0,0,250)
                    g.addColorStop(0,"#fffce2");g.addColorStop(.045,gold)
                    g.addColorStop(.25,Qt.alpha(gold,.24));g.addColorStop(.56,Qt.alpha(gold,.07))
                    g.addColorStop(.61,Qt.alpha(gold,.28));g.addColorStop(1,Qt.alpha(gold,0))
                    c.fillStyle=g;c.fillRect(-250,-250,500,500)
                    for(let i=0;i<64;i++){
                        c.rotate(tau/64);c.fillStyle=gold;c.globalAlpha=random()*.42
                        c.fillRect(48+random()*98,0,110,.7)
                    }
                    for(let r of [36,68,87,143,156,194,220,238])arc(r,0,tau,.7,.5)
                    return
                }
                if(index===1 || index===2){
                    let r=index===1?227:183
                    for(let i=0;i<360;i++){
                        c.rotate(tau/360);c.globalAlpha=.25+random()*.65;c.fillStyle=gold
                        c.fillRect(r,0,i%15===0?16:i%5===0?8:3,i%15===0?2:.8)
                    }
                    for(let i=0;i<60;i++){
                        let a=random()*tau
                        arc(r-random()*29,a,a+random()*.8,i%10===0?6:1,random()*.8+.15)
                    }
                    for(let i=0;i<300;i++){
                        const a=random()*tau,d=149+(random()-.5)*random()**3*167
                        c.globalAlpha=random();c.fillStyle=i%4===0?"#fff9ce":gold
                        c.fillRect(d*Math.cos(a),d*Math.sin(a),random()*2.6,random()*2)
                    }
                    return
                }
                for(let j=0;j<27;j++){
                    c.rotate(tau/3+.035);c.lineWidth=j%4===0?1.8:.6
                    c.globalAlpha=random()*.75+.2;c.strokeStyle=j%3===0?"#fff8bf":gold
                    c.beginPath();c.moveTo(0,0);c.bezierCurveTo(-60,-24,-18,-85,104,-28+j*2);c.stroke()
                }
                for(let i=0;i<95;i++){
                    let a=random()*tau
                    arc(16+random()*95,a,a+random()*1.7,random()*2,random()*.85)
                }
            }
        }
    }
}
