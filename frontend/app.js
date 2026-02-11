// Main application logic
(function() {
    'use strict';

    document.addEventListener('DOMContentLoaded', function() {
        // Set portal title
        const titleElement = document.getElementById('portal-title');
        if (titleElement && window.APP_CONFIG && window.APP_CONFIG.portalTitle && typeof window.APP_CONFIG.portalTitle === 'string') {
            titleElement.textContent = window.APP_CONFIG.portalTitle;
        }
        
        // Add logout button event listener
        const logoutBtn = document.getElementById('logout-btn');
        if (logoutBtn) {
            logoutBtn.addEventListener('click', logout);
        }
        
        // Add region selector event listener
        const regionSelect = document.getElementById('region-select');
        if (regionSelect) {
            regionSelect.addEventListener('change', function() {
                const idToken = getCookie('openIdToken');
                if (idToken) {
                    // Disable selector during load
                    regionSelect.disabled = true;
                    getChatEmbedUrl(idToken);
                }
            });
        }
        
        const urlParams = new URLSearchParams(window.location.search);
        const authCode = urlParams.get('code');
        const idToken = getCookie('openIdToken');
        
        if (authCode) {
            exchangeCodeForTokens(authCode);
        } else if (idToken) {
            getChatEmbedUrl(idToken);
        } else {
            redirectToLogin();
        }
    });

    function redirectToLogin() {
        const config = window.APP_CONFIG;
        if (!config || !config.cognitoDomainUrl || !config.cognitoClientId || !config.redirectUri) {
            console.error('Configuration error: Missing required OAuth configuration');
            const container = document.getElementById('quicksight-embed');
            if (container) {
                container.textContent = '';
                const div = document.createElement('div');
                div.style.cssText = 'padding: 40px; text-align: center; color: #dc3545;';
                div.textContent = 'Configuration error. Please contact administrator.';
                container.appendChild(div);
            }
            return;
        }
        
        const loginUrl = config.cognitoDomainUrl + '/oauth2/authorize?client_id=' + 
                        encodeURIComponent(config.cognitoClientId) + 
                        '&response_type=code&scope=openid+profile&redirect_uri=' + 
                        encodeURIComponent(config.redirectUri);
        window.location.href = loginUrl;
    }

    async function exchangeCodeForTokens(authCode) {
        try {
            if (!window.APP_CONFIG || !window.APP_CONFIG.apiUrl) {
                throw new Error('Configuration missing');
            }
            const response = await fetch(window.APP_CONFIG.apiUrl + '?code=' + encodeURIComponent(authCode));
            if (!response.ok) {
                throw new Error('HTTP error ' + response.status);
            }
            const result = await response.json();
            
            if (result.id_token) {
                setCookie('openIdToken', result.id_token);
                window.history.replaceState({}, document.title, window.location.pathname);
                getChatEmbedUrl(result.id_token);
            } else {
                throw new Error('No token received');
            }
        } catch (error) {
            console.error('Token exchange error:', error);
            const container = document.getElementById('quicksight-embed');
            container.textContent = '';
            const div = document.createElement('div');
            div.style.cssText = 'padding: 40px; text-align: center; color: #dc3545;';
            div.textContent = 'Authentication error. Please try again.';
            container.appendChild(div);
        }
    }

    async function getChatEmbedUrl(idToken) {
        try {
            if (!window.APP_CONFIG || !window.APP_CONFIG.apiUrl) {
                throw new Error('Configuration missing');
            }
            const logoutBtn = document.getElementById('logout-btn');
            if (logoutBtn) {
                logoutBtn.style.display = 'block';
            }
            
            // Get selected region from dropdown
            const regionSelect = document.getElementById('region-select');
            const selectedRegion = regionSelect ? regionSelect.value : '';
            
            const apiUrl = window.APP_CONFIG.apiUrl + '?mode=getChatUrl' + (selectedRegion ? '&region=' + encodeURIComponent(selectedRegion) : '');
            
            const response = await fetch(apiUrl, {
                method: 'GET',
                headers: {
                    'Authorization': 'Bearer ' + idToken
                }
            });
            if (!response.ok && response.status !== 403) {
                throw new Error('HTTP error ' + response.status);
            }
            const result = await response.json();
            
            if (response.status === 403 && result.access_required) {
                const container = document.getElementById('quicksight-embed');
                container.textContent = '';
                
                const div = document.createElement('div');
                div.style.cssText = 'padding: 40px; text-align: center; color: #721c24; background: #f8d7da; border: 1px solid #f5c6cb; border-radius: 8px; margin: 20px;';
                
                const h3 = document.createElement('h3');
                h3.style.marginTop = '0';
                h3.textContent = 'Access Required';
                
                const p1 = document.createElement('p');
                p1.textContent = result.message || 'Access denied';
                
                const p2 = document.createElement('p');
                p2.style.cssText = 'font-size: 14px; color: #495057; margin-top: 20px;';
                p2.textContent = 'Logged in as: ' + (result.user || 'Unknown');
                
                div.appendChild(h3);
                div.appendChild(p1);
                div.appendChild(p2);
                container.appendChild(div);
                
                // Re-enable region selector
                if (regionSelect) regionSelect.disabled = false;
                return;
            }
            
            if (result.ChatEmbedUrl) {
                embedQuickSightChat(result.ChatEmbedUrl);
            } else {
                throw new Error('No chat URL received');
            }
        } catch (error) {
            console.error('Chat URL error:', error);
            const container = document.getElementById('quicksight-embed');
            container.textContent = '';
            const div = document.createElement('div');
            div.style.cssText = 'padding: 40px; text-align: center; color: #dc3545;';
            div.textContent = 'Failed to load chat. Please refresh the page.';
            container.appendChild(div);
            
            // Re-enable region selector
            const regionSelect = document.getElementById('region-select');
            if (regionSelect) regionSelect.disabled = false;
        }
    }

    async function embedQuickSightChat(embedUrl) {
        try {
            if (window.quickChatExperience && typeof window.quickChatExperience.unmount === 'function') {
                window.quickChatExperience.unmount();
            }
            
            const container = document.getElementById('quicksight-embed');
            container.textContent = '';
            const loadingDiv = document.createElement('div');
            loadingDiv.style.cssText = 'text-align: center; padding: 40px; color: #666;';
            loadingDiv.textContent = 'Loading chat...';
            container.appendChild(loadingDiv);
            
            if (!window.QuickSightEmbedding) {
                throw new Error('QuickSight Embedding SDK not loaded');
            }
            const { createEmbeddingContext } = QuickSightEmbedding;
            
            const embeddingContext = await createEmbeddingContext({
                onChange: (changeEvent, metadata) => {
                    if (changeEvent.eventName === 'CONTEXT_CHANGED') {
                        console.log('Embedding context changed:', changeEvent);
                    }
                }
            });
            
            const config = window.APP_CONFIG && window.APP_CONFIG.chatConfig ? window.APP_CONFIG.chatConfig : {};
            
            const frameOptions = {
                url: embedUrl,
                container: '#quicksight-embed',
                height: '100%',
                width: '100%',
                onChange: (changeEvent, metadata) => {
                    switch (changeEvent.eventName) {
                        case 'FRAME_MOUNTED':
                            console.log('Chat frame mounted successfully');
                            break;
                        case 'FRAME_LOADED':
                            console.log('Chat frame loaded successfully');
                            const loadingDiv = document.querySelector('#quicksight-embed > div');
                            if (loadingDiv && loadingDiv.textContent && loadingDiv.textContent.includes('Loading')) {
                                loadingDiv.remove();
                            }
                            // Re-enable region selector
                            const regionSelect = document.getElementById('region-select');
                            if (regionSelect) regionSelect.disabled = false;
                            break;
                    }
                }
            };
            
            const contentOptions = {
                promptOptions: {
                    allowFileAttachments: config.allowFileAttachments === true || config.allowFileAttachments === 'true',
                    initialPrompt: config.initialPrompt || 'Hello! How can I help you today?',
                    showAgentKnowledgeBoundary: config.showAgentKnowledgeBoundary === true || config.showAgentKnowledgeBoundary === 'true',
                    showWebSearch: config.showWebSearch === true || config.showWebSearch === 'true'
                },
                footerOptions: {
                    showBrandAttribution: config.showBrandAttribution === true || config.showBrandAttribution === 'true',
                    showUsagePolicy: config.showUsagePolicy === true || config.showUsagePolicy === 'true'
                },
                onMessage: async (messageEvent, experienceMetadata) => {
                    switch (messageEvent.eventName) {
                        case 'CONTENT_LOADED':
                            console.log('Chat content loaded successfully');
                            break;
                        case 'ERROR_OCCURRED':
                            console.error('Chat error occurred:', messageEvent);
                            break;
                    }
                }
            };
            
            const embeddedQuickChatExperience = await embeddingContext.embedQuickChat(frameOptions, contentOptions);
            window.quickChatExperience = embeddedQuickChatExperience;
            
        } catch (error) {
            console.error('Embedding error:', error);
            const container = document.getElementById('quicksight-embed');
            container.textContent = '';
            const div = document.createElement('div');
            div.style.cssText = 'padding: 40px; text-align: center; color: #dc3545;';
            
            const h3 = document.createElement('h3');
            h3.textContent = 'Chat Unavailable';
            
            const p = document.createElement('p');
            p.textContent = 'Unable to load chat interface. Please refresh the page or contact support.';
            
            div.appendChild(h3);
            div.appendChild(p);
            container.appendChild(div);
        }
    }

    function getCookie(name) {
        const escapedName = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        const v = document.cookie.match('(^|;) ?' + escapedName + '=([^;]*)(;|$)');
        return v ? decodeURIComponent(v[2]) : null;
    }

    function setCookie(name, value) {
        if (!name || typeof name !== 'string' || /[;\r\n]/.test(name)) {
            throw new Error('Invalid cookie name');
        }
        if (!value || typeof value !== 'string' || /[;\r\n]/.test(value)) {
            throw new Error('Invalid cookie value');
        }
        document.cookie = name + "=" + encodeURIComponent(value) + "; Max-Age=3600; SameSite=Strict; Secure; Path=/";
    }

    function logout() {
        document.cookie = 'openIdToken=; Max-Age=0; SameSite=Strict; Secure; Path=/';
        const config = window.APP_CONFIG;
        if (config && config.cognitoDomainUrl && config.cognitoClientId && config.redirectUri) {
            const logoutUrl = config.cognitoDomainUrl + '/logout?client_id=' + 
                            encodeURIComponent(config.cognitoClientId) + 
                            '&logout_uri=' + encodeURIComponent(config.redirectUri);
            window.location.href = logoutUrl;
        } else {
            window.location.reload();
        }
    }

})();
