/* Local Hands-Free AI Voice Assistant */

App.page('voice-assistant', () => {

    const stage = $('#voiceStage');
    const orb = $('#orb');
    const start = $('#startBtn');
    const stop = $('#stopBtn');
    const lang = $('#lang');
    const speakOn = $('#speakOn');
    const log = $('#voiceLog');
    const input = $('#textCmd');

    const AC =
        window.AudioContext ||
        window.webkitAudioContext;

    const synth = window.speechSynthesis;

    const supported = Boolean(
        AC && navigator.mediaDevices?.getUserMedia
    );

    let active = false;
    let busy = false;
    let session = 0;
    let capture = null;
    let speaking = false;
    let request = null;

    const meter = document.createElement('meter');

    meter.min = 0;
    meter.max = 1;
    meter.value = 0;
    meter.style.width = '160px';
    meter.style.margin = '10px auto';

    meter.setAttribute(
        'aria-label',
        'Microphone volume'
    );

    $('#transcript').before(meter);

    const visualizer = document.createElement("div");

    visualizer.className = "voice-visualizer";
    visualizer.setAttribute("aria-hidden", "true");

    const bars = Array.from({ length: 32 }, () => {

        const bar = document.createElement("span");

        visualizer.append(bar);

        return bar;
    });

    meter.before(visualizer);

    const levelLabel = document.createElement("div");

    levelLabel.className = "voice-level-label";
    levelLabel.textContent = "Microphone level";

    visualizer.before(levelLabel);

    function updateVisualizer(level) {

        level = Math.max(0, Math.min(1, level));

        bars.forEach((bar, index) => {

            const center = (bars.length - 1) / 2;

            const weight =
                1 - Math.abs(index - center) / center;

            const height =
                6 + level * 52 * (0.2 + weight * 0.8);

            bar.style.height = `${height}px`;
        });
    }


    function state(s, label, sub = '') {

        stage.dataset.state = s;

        $('#stateLabel').textContent = label;
        $('#stateSub').textContent = sub;
        $('#voiceStatus').textContent = label;

        start.disabled =
            !supported || active || busy;

        stop.disabled =
            !active && !speaking;

        orb.disabled =
            !supported || (!active && busy);

        orb.setAttribute(
            'aria-label',
            active
                ? 'End conversation'
                : 'Start listening'
        );
    }


    function transcript(text, partial = false) {

        $('#transcript').innerHTML = `
            <small>
                ${
                    partial
                    ? 'Listening — provisional'
                    : 'You said'
                }
            </small>

            <span>
                ${esc(text || 'Your words will appear here…')}
            </span>
        `;
    }


    function add(role, html, plain) {

        const el = document.createElement('div');

        el.className = 'msg ' + role;

        el.innerHTML = `
            <span class="avatar">
                <i class="fa-solid fa-${
                    role === 'bot' ? 'robot' : 'user'
                }"></i>
            </span>

            <div class="bubble">
                ${plain ? `<p>${esc(plain)}</p>` : html}
                <time>${Util.time()}</time>
            </div>
        `;

        log.appendChild(el);

        log.scrollTop = log.scrollHeight;
    }


    function release(c) {

        if (!c) return;

        clearInterval(c.timer);

        c.node.onaudioprocess = null;

        c.stream.getTracks().forEach(track => {
            track.stop();
        });

        c.ctx.close().catch(() => {});

        meter.value = 0;
        updateVisualizer(0);

        if (capture === c) {
            capture = null;
        }
    }


    function end() {

        active = false;

        session++;


        release(capture);

        request?.abort();

        synth?.cancel();

        speaking = false;

        state(
            busy ? 'processing' : 'idle',
            busy
                ? 'Finishing submitted request…'
                : 'Ready',
            'Tap Start to begin a new conversation'
        );
    }


    function wav(c) {

        const n = c.blocks.reduce(
            (a, b) => a + b.length,
            0
        );

        const buf = new ArrayBuffer(44 + n * 2);

        const v = new DataView(buf);

        const str = (offset, text) => {

            for (let i = 0; i < text.length; i++) {

                v.setUint8(
                    offset + i,
                    text.charCodeAt(i)
                );
            }
        };

        str(0, 'RIFF');

        v.setUint32(4, 36 + n * 2, true);

        str(8, 'WAVE');
        str(12, 'fmt ');

        v.setUint32(16, 16, true);
        v.setUint16(20, 1, true);
        v.setUint16(22, 1, true);

        v.setUint32(24, c.ctx.sampleRate, true);
        v.setUint32(28, c.ctx.sampleRate * 2, true);

        v.setUint16(32, 2, true);
        v.setUint16(34, 16, true);

        str(36, 'data');

        v.setUint32(40, n * 2, true);

        let offset = 44;

        for (const block of c.blocks) {

            for (const x of block) {

                v.setInt16(
                    offset,
                    Math.round(
                        Math.max(-1, Math.min(1, x)) * 32767
                    ),
                    true
                );

                offset += 2;
            }
        }

        return new Blob(
            [buf],
            { type: 'audio/wav' }
        );
    }


    async function recognize(blob, language) {

        const controller = new AbortController();

        request = controller;

        const timeout = setTimeout(
            () => controller.abort(),
            60000
        );

        try {

            const form = new FormData();

            form.append('audio', blob, 'voice.wav');

            form.append('language', language);

            const response = await fetch(
                '/api/voice/transcribe',
                {
                    method: 'POST',
                    credentials: 'same-origin',
                    body: form,
                    signal: controller.signal
                }
            );

            if (response.status === 401) {

                location.href = '/user/login';

                throw Error('Please sign in again.');
            }

            const data = await response.json();

            if (!response.ok) {

                throw Error(
                    typeof data.detail === 'string'
                        ? data.detail
                        : 'Transcription failed.'
                );
            }

            return String(data.text || '').trim();

        } finally {

            clearTimeout(timeout);

            if (request === controller) {
                request = null;
            }
        }
    }


        function say(text, id) {

        if (id !== session) return;

        if (!synth || !speakOn.checked || !text) {

            resume(id);

            return;
        }

        speaking = true;

        state(
            'speaking',
            'Speaking…',
            'Microphone paused'
        );

        const spokenText = String(text)
            .replace(/\*\*/g, '')
            .replace(/₹/g, ' rupees ')
            .replace(/https?:\/\/\S+/g, '')
            .trim();

        const utterance =
            new SpeechSynthesisUtterance(spokenText);

        const selectedLanguage = lang.value;

        utterance.lang = selectedLanguage;

        utterance.rate = 1.05;

        utterance.pitch = 1;

        const voices = synth.getVoices();

        const selectedVoice =

            voices.find(
                voice =>
                    voice.lang.toLowerCase() ===
                    selectedLanguage.toLowerCase()
            )

            ||

            voices.find(
                voice =>
                    voice.lang.startsWith(
                        selectedLanguage.split('-')[0]
                    )
            );

        if (selectedVoice) {

            utterance.voice = selectedVoice;
        }

        let completed = false;

        let watchdog;

        const done = () => {

            if (completed) return;

            completed = true;

            clearTimeout(watchdog);

            if (id !== session) return;

            speaking = false;

            resume(id);
        };

        utterance.onend = done;

        utterance.onerror = done;

        watchdog = setTimeout(() => {

            if (
                completed ||
                id !== session
            ) return;

            synth.cancel();

            done();

        }, Math.max(
            15000,
            spokenText.length * 100
        ));

        synth.speak(utterance);
    }



    function resume(id) {

        if (id !== session) return;

        if (active) {

            state(
                'idle',
                'Ready',
                'Listening again shortly…'
            );

            setTimeout(() => {

                if (
                    active &&
                    id === session &&
                    !capture &&
                    !busy &&
                    !speaking
                ) {

                    listen(id);
                }

            }, 400);

        } else {

            state('idle', 'Ready');
        }
    }


    async function send(text, id = session, label = text) {

        if (
            busy ||
            !text ||
            id !== session
        ) return;

        busy = true;

        input.value = '';

        transcript(label);

        add('user', '', label);

        state(
            'processing',
            'Thinking…',
            'Pharmacy agents are processing your command'
        );

        let answer = '';

        try {

            const result = await Assistant.respond(
                text,
                { voice: true }
            );

            add('bot', result.html);

            answer = result.speech;

                        if (
                result.action?.type === 'INITIATE_PAYMENT' ||
                result.action?.type === 'UPLOAD_PRESCRIPTION'
            ) {

                active = false;
            }

        } catch (error) {

            console.error(error);

            active = false;

            add(
                'bot',
                '<p>Request failed. Check your cart before retrying.</p>'
            );

        } finally {

            busy = false;
        }

        if (id === session) {

            say(answer, id);

        } else {

            state('idle', 'Ready');
        }
    }


        function command(text, id) {

        if (
            !text ||
            !text.trim() ||
            id !== session ||
            busy
        ) return;

        const clean = text
            .toLowerCase()
            .replace(/[’‘]/g, "'")
            .replace(/[.,!?;:]/g, ' ')
            .replace(/\b(please|kindly)\b/g, '')
            .replace(/\s+/g, ' ')
            .trim();

                const stopCommands = new Set([

            'stop listening',
            'end conversation',
            'stop conversation',
            'stop',

            // Hindi
            'सुनना बंद करो',
            'बातचीत बंद करो',
            'रुक जाओ',

            // Marathi
            'ऐकणे बंद करा',
            'बोलणे बंद करा',
            'थांबा',
            'संवाद बंद करा'

        ]);

        const stopText = clean
            .replace(/[।॥]/g, '')
            .trim();

        if (stopCommands.has(stopText)) {

            end();

            return;
        }

        const readOnlyCommands = [

            {
                pattern: /^(show|view|display|open) (me )?(my |the )?(cart|card)$/,
                command: 'Show my cart'
            },

            {
                pattern: /^what is (in|inside) (my |the )?cart$/,
                command: 'Show my cart'
            },

            {
                pattern: /^(what is|what's|tell me|show me|how much is) (my |the )?total( price| cost| amount| bill)?$/,
                command: 'How much is my total'
            },

            {
                pattern: /^(cart total|total price|total amount|total cost|total bill)$/,
                command: 'How much is my total'
            },

            {
                pattern: /^(how much|what) (do i have to|should i|do i need to) pay$/,
                command: 'How much is my total'
            },

            {
                pattern: /^(show|view|display) (me )?(my )?(orders|order history)$/,
                command: 'Show my orders'
            }

        ];

        const matchedCommand = readOnlyCommands.find(
            item => item.pattern.test(clean)
        );

        if (matchedCommand) {

            send(matchedCommand.command, id);

            return;
        }

        // Let the Supervisor Agent handle intent,
        // clarification and confirmation.

        send(text.trim(), id);
    }



    async function finish(c) {

        if (c.finishing) return;

        c.finishing = true;

        const blob = wav(c);

        release(c);

        if (c.partial) {

            await c.partial;
        }

        if (
            !active ||
            c.id !== session
        ) return;

        state(
            'transcribing',
            'Recognising speech…',
            'Local Whisper is processing your command'
        );

        try {

            const text = await recognize(
                blob,
                c.language
            );

            if (
                !active ||
                c.id !== session
            ) return;

            if (!text) {

                resume(c.id);

                return;
            }

            transcript(text);

            command(text, c.id);

        } catch (error) {

            if (c.id === session) {

                end();

                Toast.show(
                    error.message,
                    'error'
                );
            }
        }
    }



    async function listen(id) {

        let stream;
        let ctx;

        try {

            stream =
                await navigator.mediaDevices.getUserMedia({

                    audio: {

                        echoCancellation: true,

                        noiseSuppression: true,

                        autoGainControl: true
                    }
                });

            if (
                !active ||
                id !== session
            ) {

                stream.getTracks().forEach(
                    track => track.stop()
                );

                return;
            }

            ctx = new AC({
                sampleRate: 16000
            });

            await ctx.resume();

            if (
                !active ||
                id !== session
            ) {

                stream.getTracks().forEach(
                    track => track.stop()
                );

                await ctx.close();

                return;
            }

            const source =
                ctx.createMediaStreamSource(stream);

            const node =
                ctx.createScriptProcessor(2048, 1, 1);

            const mute = ctx.createGain();

            mute.gain.value = 0;

            const c = {

                id,

                stream,

                ctx,

                node,

                blocks: [],

                started: performance.now(),

                lastVoice: 0,

voiced: 0,

noiseFloor: 0.004,

speechStarted: false,

speechStartedAt: 0,
                partial: null,

                lastPartial: 0,

                finishing: false,

                language: lang.value.split('-')[0]
            };

            capture = c;


            // Capture microphone samples

            node.onaudioprocess = event => {

                if (c.finishing) return;

                const block = new Float32Array(
                    event.inputBuffer.getChannelData(0)
                );

                c.blocks.push(block);

                const rms = Math.sqrt(

                    block.reduce(
                        (sum, x) => sum + x * x,
                        0
                    ) / block.length
                );

                meter.value = Math.min(
                    1,
                    rms * 8
                );

                updateVisualizer(meter.value);

                                // Adaptive speech activity detection

                const now = performance.now();

                const threshold = Math.min(
                    0.045,
                    Math.max(
                        0.012,
                        c.noiseFloor * 3
                    )
                );

                if (rms > threshold) {

                    if (!c.speechStarted) {

                        c.speechStarted = true;

                        c.speechStartedAt = now;
                    }

                    c.lastVoice = now;

                    c.voiced +=
                        block.length / ctx.sampleRate;

                } else if (!c.speechStarted) {

                    c.noiseFloor =
                        c.noiseFloor * 0.95 +
                        rms * 0.05;
                }
            };

            source.connect(node);

            node.connect(mute);

            mute.connect(ctx.destination);

            transcript('');

            state(
                'listening',
                'Listening…',
                'Speak naturally; pause to send'
            );


                        // Automatic end-of-speech detection

            c.timer = setInterval(() => {

                if (c.finishing) return;

                const now = performance.now();

                const age = now - c.started;

                const silenceDuration =
                    now - c.lastVoice;

                const speechDuration =
                    c.speechStarted
                        ? now - c.speechStartedAt
                        : 0;

                // Submit after a natural speaking pause.

                if (
                    c.speechStarted &&
                    c.voiced >= 0.25 &&
                    silenceDuration >= 1200
                ) {

                    finish(c);

                    return;
                }

                // Limit long utterances.

                if (
                    c.speechStarted &&
                    speechDuration >= 15000
                ) {

                    finish(c);

                    return;
                }

                // Stop if the user does not speak.

                if (
                    !c.speechStarted &&
                    age >= 20000
                ) {

                    end();

                    return;
                }

                // Ignore prolonged accidental noise.

                if (age >= 25000) {

                    if (c.voiced >= 0.25) {

                        finish(c);

                    } else {

                        end();
                    }
                }

            }, 100);

        } catch (error) {

            stream?.getTracks().forEach(
                track => track.stop()
            );

            ctx?.close().catch(() => {});

            if (id === session) {

                end();

                Toast.show(
                    error.message,
                    'error'
                );
            }
        }
    }


    function begin() {

        if (
            active ||
            busy ||
            !supported
        ) return;

        active = true;

        const id = ++session;

        state(
            'listening',
            'Opening microphone…'
        );

        listen(id);
    }


    function manual(text, label) {

        if (busy) return;

        end();

        send(
            String(text || '').trim()
        );
    }


    // Microphone controls

    start.onclick = begin;

    stop.onclick = end;

    orb.onclick = () => {

        if (active) {

            end();

        } else {

            begin();
        }
    };


    // Manual text input

    $('#textForm').addEventListener(
        'submit',
        event => {

            event.preventDefault();

            manual(input.value);
        }
    );


    // Suggested commands

    $('#cmdChips').addEventListener(
        'click',
        event => {

            const button =
                event.target.closest('[data-cmd]');

            if (button) {

                manual(button.dataset.cmd);
            }
        }
    );


    $('#resetVoice').addEventListener("click", async () => {
        if (busy || !await Modal.confirm({
            title: "Reset this voice conversation?",
            message: "This clears voice history and pending selections for this session. Your cart and orders stay available.",
            confirmText: "Reset",
            danger: true,
        }) || busy) return;
        end();
        busy = true;
        try {
            await Assistant.reset("voice");
            await restoreVoiceHistory();
            Toast.show("Voice conversation reset.", "info");
        } catch (error) {
            Toast.show(error.message, "error");
        } finally {
            busy = false;
        }
    });

    Assistant.bindReplies(log, () => busy, manual);

    // Release microphone when leaving the page

    window.addEventListener(
        'pagehide',
        end
    );


    // Browser compatibility

    if (!supported) {

        $('#compat').hidden = false;

        $('#compat').textContent =
            'Microphone unavailable. Use the text input.';
    }


    if (!synth) {

        speakOn.checked = false;

        speakOn.disabled = true;
    }





        async function restoreVoiceHistory() {

        try {

            const response = await fetch(
                '/api/chat/history?channel=voice',
                {
                    credentials: 'same-origin',
                    cache: 'no-store'
                }
            );

            if (!response.ok) {

                return false;
            }

            const data = await response.json();

            const messages = data.messages || [];

            if (!messages.length) {

                return false;
            }

            log.innerHTML = '';

            for (const message of messages) {

                if (
                    message.role === 'user' ||
                    message.role === 'bot'
                ) {

                    add(
                        message.role,
                        '',
                        message.content
                    );
                }
            }

            log.scrollTop = log.scrollHeight;

            return true;

        } catch (error) {

            console.error(
                'Voice history error:',
                error
            );

            return false;
        }
    }

        // Initial interface

    async function initializeVoice() {

    busy = true;

    state(
        'processing',
        'Loading conversation...'
    );

    transcript('');

    const resumeParams = new URLSearchParams(
        window.location.search
    );

    let paymentResumeFailed = false;

    if (resumeParams.get("resume") === "payment") {

        try {

            const orderId = Number(
                resumeParams.get("order_id")
            );

            if (
                !Number.isSafeInteger(orderId) ||
                orderId <= 0
            ) {
                throw new Error("Invalid order ID.");
            }

            const response = await fetch(
                "/api/chat/payment/resume",
                {
                    method: "POST",

                    credentials: "same-origin",

                    headers: {
                        "Content-Type": "application/json"
                    },

                    body: JSON.stringify({
                        order_id: orderId,
                        channel: "voice"
                    })
                }
            );

            const result = await response.json();

            if (!response.ok) {

                throw new Error(
                    typeof result.detail === "string"
                        ? result.detail
                        : "Unable to confirm payment."
                );
            }

            history.replaceState(
                null,
                "",
                window.location.pathname
            );

        } catch (error) {

            console.error(
                "Voice payment resume error:",
                error
            );

            paymentResumeFailed = true;
        }
    }

    const restored = await restoreVoiceHistory();

    if (!restored) {

        add(
            'bot',
            '<p>Hello! I am your AI pharmacy assistant.</p>' +
            '<p>Tell me which medicines you need.</p>' +
            '<p>I will ask whenever clarification is required.</p>' +
            '<p>Say "Stop listening" to end the conversation.</p>'
        );
    }

    if (paymentResumeFailed) {

        add(
            'bot',
            '<p>Unable to restore payment confirmation. ' +
            'Please check My Orders or refresh this page.</p>'
        );
    }

    busy = false;

    state(
        'idle',
        'Ready',
        'Tap Start to begin hands-free conversation'
    );

    if (resumeParams.get("resume") === "prescription") {

        history.replaceState(
            null,
            "",
            window.location.pathname
        );

        manual('Recheck checkout');
    }
}
    initializeVoice();

});
