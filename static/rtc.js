// Media stays in the browser's native video decoder. SDP goes through Flask.
window.createRtcWall = function () {
    const peers = new Map();
    const retry = new Map();
    const waiting = new Map();
    const supported = window.isSecureContext && window.RTCPeerConnection;
    const close = token => fetch('/api/rtc/close', {
        method:'POST', body:token, keepalive:true
    }).catch(() => {});
    function stop(id) {
        const peer = peers.get(id);
        if (!peer) return;
        peers.delete(id);
        peer.pc.close();
        if (peer.session) close(peer.session);
        peer.source = null;
    }
    function fail(peer) {
        if (peers.get(peer.id) !== peer) return;
        stop(peer.id);
        const delay = Math.min(90000, (retry.get(peer.id)?.delay || 5000) * 2);
        retry.set(peer.id, {until:performance.now()+delay, delay});
    }
    async function connect(peer) {
        const {pc, id, quality} = peer;
        try {
            pc.addTransceiver('video', {direction:'recvonly'});
            pc.ontrack = event => {
                peer.source = new MediaStream([event.track]);
                event.track.onended = () => fail(peer);
            };
            pc.onconnectionstatechange = () => {
                if (pc.connectionState === 'failed') fail(peer);
            };
            await pc.setLocalDescription(await pc.createOffer());
            if (pc.iceGatheringState !== 'complete') await new Promise(resolve => {
                pc.onicegatheringstatechange = () => {
                    if (pc.iceGatheringState === 'complete') resolve();
                };
                setTimeout(resolve, 1800);
            });
            if (peers.get(id) !== peer) return;
            const result = await fetch('/api/rtc/'+id+'/'+quality, {
                method:'POST', headers:{'Content-Type':'application/sdp'},
                body:pc.localDescription.sdp, signal:AbortSignal.timeout(14000)
            });
            if (!result.ok) throw Error();
            const reply = await result.json();
            if (peers.get(id) !== peer) return close(reply.session);
            peer.session = reply.session;
            peer.profile = reply.profile;
            await pc.setRemoteDescription({type:'answer', sdp:reply.answer});
        } catch { fail(peer); }
    }
    function reset() {
        for (const id of peers.keys()) stop(id);
        retry.clear();
        waiting.clear();
    }
    function sync(ids, main, videos) {
        const jpeg = [], playing = {};
        for (const id of peers.keys()) if (!ids.includes(id)) stop(id);
        for (const id of waiting.keys()) if (!ids.includes(id)) waiting.delete(id);
        for (const id of retry.keys()) if (!ids.includes(id)) retry.delete(id);
        const now = performance.now();
        for (const id of ids) {
            const quality = main === id ? 'main' : 'sub';
            let peer = peers.get(id);
            if (peer && peer.quality !== quality) {
                stop(id);
                retry.delete(id);
                peer = null;
            }
            if (!peer && supported && !(retry.get(id)?.until > now) &&
                [...peers.values()].filter(p => !p.last).length < 3) {
                try {
                    peer = {id, quality, pc:new RTCPeerConnection(), start:now};
                    peers.set(id, peer);
                    connect(peer);
                } catch { peer = null; }
            }
            // Don't launch a decoder for every queued camera during a normal grid start.
            if (!peer && supported && !retry.has(id)) {
                if (!waiting.has(id)) waiting.set(id, now);
                if (now - waiting.get(id) < 6000) continue;
            } else {
                waiting.delete(id);
            }
            const elements = videos.filter(v => Number(v.dataset.rtc) === id);
            if (peer?.source) {
                for (const video of elements) {
                    if (video.srcObject !== peer.source) {
                        video.muted = true;
                        video.srcObject = peer.source;
                        video.play().catch(() => {});
                    }
                }
                const video = elements[0];
                if (video?.readyState >= 2) {
                    const count = video.getVideoPlaybackQuality?.().totalVideoFrames ?? video.currentTime;
                    if (count > 0 && count !== peer.count) {
                        peer.last = now;
                        peer.count = count;
                        retry.delete(id);
                    }
                }
            }
            if (peer?.last && now - peer.last < 2500) {
                playing[id] = peer.profile;
                continue;
            }
            if (peer && (peer.last ? now-peer.last > 5500 : now-peer.start > 17000)) fail(peer);
            if (!peer || retry.has(id) || peer.last || now-peer.start > 5000) jpeg.push(id);
        }
        return {jpeg, playing};
    }
    return {sync, reset};
};
