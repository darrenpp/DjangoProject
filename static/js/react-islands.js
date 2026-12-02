/*
 * Progressive React islands for the PNG Regulatory Bodies platform.
 *
 * Django remains the source of truth for pages, URLs, roles, CSRF protection,
 * and all approval workflows.  These small components enhance existing
 * controls only; if JavaScript or React is unavailable, the server-rendered
 * Bootstrap interface continues to work unchanged.
 */
(function (window, document) {
    'use strict';

    var React = window.React;
    var ReactDOM = window.ReactDOM;
    if (!React || !ReactDOM || typeof ReactDOM.createRoot !== 'function') {
        return;
    }

    var h = React.createElement;
    var useEffect = React.useEffect;
    var useState = React.useState;

    function text(host, name, fallback) {
        var value = host.getAttribute('data-' + name);
        return value === null || value === '' ? (fallback || '') : value;
    }

    function enabled(host, name) {
        return text(host, name, 'false') === 'true';
    }

    function icon(name) {
        return h('i', {
            className: 'fas fa-' + name + ' mr-1',
            'aria-hidden': 'true'
        });
    }

    function dispatchAssistantStatus(message, tone) {
        document.dispatchEvent(new CustomEvent('ndoh:assistant-status', {
            detail: {
                message: message || 'Assistant ready.',
                tone: tone || 'ready'
            }
        }));
    }

    window.ndohReactIslands = window.ndohReactIslands || {};
    window.ndohReactIslands.notifyAssistantStatus = dispatchAssistantStatus;

    function VoiceControls() {
        var voiceState = useState([]);
        var voices = voiceState[0];
        var setVoices = voiceState[1];
        var selectedState = useState('');
        var selectedUri = selectedState[0];
        var setSelectedUri = selectedState[1];
        var languageState = useState('en');
        var selectedLanguage = languageState[0];
        var setSelectedLanguage = languageState[1];
        var languageOptionsState = useState([]);
        var languageOptions = languageOptionsState[0];
        var setLanguageOptions = languageOptionsState[1];
        var statusState = useState('Loading voices available on this device...');
        var status = statusState[0];
        var setStatus = statusState[1];
        var autoState = useState(false);
        var autoVoice = autoState[0];
        var setAutoVoice = autoState[1];

        useEffect(function () {
            var controller = window.ndohAssistantVoice;
            if (!controller || !controller.isSupported()) {
                setStatus('Voice output is not supported by this browser. You can still use the assistant by text.');
                return undefined;
            }
            function refreshVoices() {
                var available = controller.getVoices();
                var selected = controller.getPreferredVoice();
                var preferredLanguage = controller.getPreferredLanguage ? controller.getPreferredLanguage() : { code: 'en', label: 'English' };
                setVoices(available);
                setSelectedUri(selected ? selected.uri : '');
                setLanguageOptions(controller.getLanguages ? controller.getLanguages() : [{ code: 'en', label: 'English' }]);
                setSelectedLanguage(preferredLanguage.code || 'en');
                if (selected) {
                    setStatus((selected.realistic ? 'Realistic ' : '') + (selected.preferred ? 'preferred female voice: ' : 'selected device voice: ') + selected.name + ' for ' + (preferredLanguage.label || 'English') + '.');
                } else {
                    setStatus('Waiting for your device voice list.');
                }
            }
            function refreshAutoVoice() {
                var replyButton = document.getElementById('staff-ai-voice-reply');
                setAutoVoice(Boolean(replyButton && replyButton.getAttribute('aria-pressed') === 'true'));
            }
            refreshVoices();
            refreshAutoVoice();
            var cancelSubscription = controller.onVoicesChanged(refreshVoices);
            var retryTimer = window.setTimeout(refreshVoices, 300);
            return function () {
                window.clearTimeout(retryTimer);
                cancelSubscription();
            };
        }, []);

        function chooseVoice(event) {
            var controller = window.ndohAssistantVoice;
            var uri = event.target.value;
            if (!controller || !uri) {
                return;
            }
            controller.setPreferredVoice(uri);
            setSelectedUri(uri);
            var selected = controller.getPreferredVoice();
            var label = selected ? selected.name : 'selected device voice';
            setStatus('Preferred assistant voice set to ' + label + '.');
            dispatchAssistantStatus('Preferred assistant voice set to ' + label + '.', 'ready');
        }

        function chooseLanguage(event) {
            var controller = window.ndohAssistantVoice;
            var code = event.target.value;
            if (!controller || !code || !controller.setPreferredLanguage) {
                return;
            }
            controller.setPreferredLanguage(code);
            var preferredLanguage = controller.getPreferredLanguage ? controller.getPreferredLanguage() : { code: code, label: code };
            var available = controller.getVoices();
            var selected = controller.getPreferredVoice();
            setLanguageOptions(controller.getLanguages ? controller.getLanguages() : languageOptions);
            setVoices(available);
            setSelectedLanguage(preferredLanguage.code || code);
            setSelectedUri(selected ? selected.uri : '');
            setStatus('Preferred read-aloud language set to ' + (preferredLanguage.label || code) + '. The platform will use the most realistic available device voice.');
            dispatchAssistantStatus('Preferred read-aloud language set to ' + (preferredLanguage.label || code) + '.', 'ready');
        }

        function previewVoice() {
            var controller = window.ndohAssistantVoice;
            if (!controller || !controller.isSupported()) {
                setStatus('Voice preview is not available in this browser.');
                return;
            }
            var preferredLanguage = controller.getPreferredLanguage ? controller.getPreferredLanguage() : { code: 'en' };
            var sample = preferredLanguage.code === 'tpi-PG'
                ? 'Gut de. Mi stap olsem PNG Regulatory Bodies AI Assistant. Mi redi long helpim yu.'
                : 'Hello. I am your PNG Regulatory Bodies AI Assistant. I am ready when you are.';
            controller.speak(sample);
            setStatus('Playing the selected assistant voice.');
        }

        function toggleAutoVoice() {
            var replyButton = document.getElementById('staff-ai-voice-reply');
            if (!replyButton || replyButton.disabled) {
                setStatus('Real-time voice reply is not available in this browser.');
                return;
            }
            replyButton.click();
            var isEnabled = replyButton.getAttribute('aria-pressed') === 'true';
            setAutoVoice(isEnabled);
            setStatus(isEnabled
                ? 'Real-time voice reply is on. New assistant answers will be read aloud.'
                : 'Real-time voice reply is off. Use Test voice or Read last answer when needed.'
            );
        }

        if (!window.ndohAssistantVoice || !window.ndohAssistantVoice.isSupported()) {
            return h('div', { className: 'react-voice-controls react-voice-controls--unavailable' }, [
                h('strong', { key: 'title' }, icon('volume-mute'), 'AI voice'),
                h('span', { key: 'status' }, status)
            ]);
        }

        return h('div', { className: 'react-voice-controls' }, [
            h('div', { className: 'react-voice-controls__copy', key: 'copy' }, [
                h('strong', { key: 'title' }, icon('headphones'), 'Preferred AI voice and language'),
                h('span', { key: 'description' }, 'Choose English or Tok Pisin. The platform uses the most realistic voice installed in this browser or device; no assistant text is sent to a voice service.')
            ]),
            h('label', { className: 'sr-only', htmlFor: 'react-assistant-language' }, 'Preferred read-aloud language'),
            h('select', {
                id: 'react-assistant-language',
                className: 'custom-select custom-select-sm react-voice-controls__select',
                value: selectedLanguage,
                onChange: chooseLanguage,
                disabled: !languageOptions.length,
                key: 'language'
            }, languageOptions.length
                ? languageOptions.map(function (language) {
                    return h('option', { value: language.code, key: language.code }, language.label);
                })
                : h('option', { value: 'en' }, 'English')
            ),
            h('label', { className: 'sr-only', htmlFor: 'react-assistant-voice' }, 'Preferred AI voice'),
            h('select', {
                id: 'react-assistant-voice',
                className: 'custom-select custom-select-sm react-voice-controls__select',
                value: selectedUri,
                onChange: chooseVoice,
                disabled: !voices.length,
                key: 'select'
            }, voices.length
                ? voices.map(function (voice) {
                    return h('option', { value: voice.uri, key: voice.uri }, voice.label);
                })
                : h('option', { value: '' }, 'Loading device voices...')
            ),
            h('div', { className: 'react-voice-controls__actions', key: 'actions' }, [
                h('button', {
                    type: 'button',
                    className: 'btn btn-outline-primary btn-sm',
                    onClick: previewVoice,
                    disabled: !voices.length,
                    key: 'preview'
                }, icon('volume-up'), 'Test voice'),
                h('button', {
                    type: 'button',
                    className: 'btn btn-primary btn-sm',
                    onClick: toggleAutoVoice,
                    disabled: !voices.length,
                    key: 'auto'
                }, icon(autoVoice ? 'pause' : 'play'), autoVoice ? 'Auto voice on' : 'Turn auto voice on')
            ]),
            h('p', { className: 'react-voice-controls__status', role: 'status', 'aria-live': 'polite', key: 'status' }, status)
        ]);
    }

    function DashboardActions(props) {
        var config = props.config;
        var initialStatus = 'Ready for a scoped, read-only question.';
        var statusState = useState(initialStatus);
        var status = statusState[0];
        var setStatus = statusState[1];
        var toneState = useState('ready');
        var tone = toneState[0];
        var setTone = toneState[1];

        useEffect(function () {
            function onAssistantStatus(event) {
                var detail = event.detail || {};
                setStatus(detail.message || initialStatus);
                setTone(detail.tone || 'ready');
            }
            document.addEventListener('ndoh:assistant-status', onAssistantStatus);
            return function () {
                document.removeEventListener('ndoh:assistant-status', onAssistantStatus);
            };
        }, []);

        function focusAssistant() {
            var input = document.getElementById(config.focusTarget);
            if (!input) {
                setStatus('The assistant input is not available on this page.');
                setTone('warning');
                return;
            }
            input.scrollIntoView({ behavior: 'smooth', block: 'center' });
            input.focus();
            setStatus('Assistant input ready. Ask one focused question for ' + config.scopeLabel + '.');
            setTone('ready');
        }

        var primaryActions = [
            h('button', {
                type: 'button',
                className: 'btn btn-primary btn-sm',
                onClick: focusAssistant,
                key: 'ask'
            }, icon('comment-dots'), 'Ask ' + config.agentLabel)
        ];

        if (config.reportsUrl) {
            primaryActions.push(h('a', {
                href: config.reportsUrl,
                className: 'btn btn-outline-primary btn-sm',
                key: 'reports'
            }, icon('folder-open'), 'My Reports'));
        }
        if (config.reviewUrl) {
            primaryActions.push(h('a', {
                href: config.reviewUrl,
                className: 'btn btn-outline-secondary btn-sm',
                key: 'review'
            }, icon('user-shield'), 'Review drafts'));
        }

        return h('section', {
            className: 'react-island-card react-dashboard-actions',
            'aria-label': 'Interactive assistant and dashboard tools'
        }, [
            h('div', { className: 'react-island-card__copy', key: 'copy' }, [
                h('div', { className: 'react-island-card__eyebrow', key: 'eyebrow' }, 'Interactive workspace'),
                h('h3', { className: 'react-island-card__title', key: 'title' }, config.agentLabel + ' tools'),
                h('p', { className: 'react-island-card__description', key: 'description' },
                    'Your current scope is ' + config.scopeLabel + '. React enhances these shortcuts while Django continues to enforce permissions and audit every official workflow.'
                )
            ]),
            h('div', { className: 'react-island-card__actions', key: 'actions' }, primaryActions),
            h(VoiceControls, { key: 'voice-controls' }),
            h('p', {
                className: 'react-island-status react-island-status--' + tone,
                role: 'status',
                'aria-live': 'polite',
                key: 'status'
            }, icon(tone === 'error' ? 'triangle-exclamation' : 'circle-info'), status),
            h('p', { className: 'react-island-card__note', key: 'note' }, config.directReports
                ? 'Reports are read-only outputs. Licence, record, payment, and notification changes still use their staff-approved workflows.'
                : 'The assistant can prepare drafts, but official record, licence, payment, and notification changes remain permission-scoped and staff-approved.'
            )
        ]);
    }

    function RecordTools(props) {
        var config = props.config;
        var statusState = useState('Use the existing search and table controls to work within your approved record scope.');
        var status = statusState[0];
        var setStatus = statusState[1];

        function focusSearch() {
            var search = document.getElementById(config.searchTarget);
            if (!search) {
                setStatus('The record search field is not available on this page.');
                return;
            }
            search.scrollIntoView({ behavior: 'smooth', block: 'center' });
            search.focus();
            setStatus('Search ' + config.modelLabel + ' using the existing permission-scoped record table.');
        }

        function clearSearch() {
            var search = document.getElementById(config.searchTarget);
            if (!search) {
                setStatus('There is no active record search to clear.');
                return;
            }
            search.value = '';
            search.dispatchEvent(new Event('input', { bubbles: true }));
            search.focus();
            setStatus('The current client-side record-table filter was cleared.');
        }

        var actions = [
            h('button', {
                type: 'button',
                className: 'btn btn-primary btn-sm',
                onClick: focusSearch,
                key: 'search'
            }, icon('search'), 'Search records'),
            h('button', {
                type: 'button',
                className: 'btn btn-outline-secondary btn-sm',
                onClick: clearSearch,
                key: 'clear'
            }, icon('eraser'), 'Clear table filter')
        ];

        if (config.createUrl) {
            actions.push(h('a', {
                href: config.createUrl,
                className: 'btn btn-success btn-sm',
                key: 'create'
            }, icon('plus'), 'Add ' + config.modelLabel));
        }
        if (config.homeUrl) {
            actions.push(h('a', {
                href: config.homeUrl,
                className: 'btn btn-outline-primary btn-sm',
                key: 'home'
            }, icon('table'), 'Records Hub'));
        }

        return h('section', {
            className: 'react-island-card react-record-tools',
            'aria-label': 'Interactive record tools'
        }, [
            h('div', { className: 'react-island-card__copy', key: 'copy' }, [
                h('div', { className: 'react-island-card__eyebrow', key: 'eyebrow' }, 'Interactive record tools'),
                h('h3', { className: 'react-island-card__title', key: 'title' }, config.modelLabel),
                h('p', { className: 'react-island-card__description', key: 'description' },
                    'These shortcuts operate only on the server-rendered table and the permissions already assigned to your account.'
                )
            ]),
            h('div', { className: 'react-island-card__actions', key: 'actions' }, actions),
            h('p', {
                className: 'react-island-status react-island-status--ready',
                role: 'status',
                'aria-live': 'polite',
                key: 'status'
            }, icon('shield-alt'), status)
        ]);
    }

    function mount(host, Component, config) {
        if (host.dataset.reactIslandMounted === 'true') {
            return;
        }
        host.dataset.reactIslandMounted = 'true';
        ReactDOM.createRoot(host).render(h(Component, { config: config }));
    }

    function initialize() {
        document.querySelectorAll('[data-react-island="dashboard-actions"]').forEach(function (host) {
            mount(host, DashboardActions, {
                agentLabel: text(host, 'agent-label', 'AI Assistant'),
                scopeLabel: text(host, 'scope-label', 'your approved office'),
                focusTarget: text(host, 'focus-target', 'staff-ai-question'),
                reportsUrl: text(host, 'reports-url'),
                reviewUrl: text(host, 'review-url'),
                directReports: enabled(host, 'direct-reports')
            });
        });

        document.querySelectorAll('[data-react-island="record-tools"]').forEach(function (host) {
            mount(host, RecordTools, {
                modelLabel: text(host, 'model-label', 'Records'),
                searchTarget: text(host, 'search-target', 'recordsGlobalSearch'),
                createUrl: text(host, 'create-url'),
                homeUrl: text(host, 'home-url')
            });
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initialize, { once: true });
    } else {
        initialize();
    }
}(window, document));
