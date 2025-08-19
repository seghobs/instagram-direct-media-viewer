/**
 * Instagram Direct Media Viewer - Node.js Version
 * Express web application for fetching Instagram Direct thread shared media
 */

const express = require('express');
const path = require('path');
const fs = require('fs').promises;
const axios = require('axios');
const moment = require('moment-timezone');
const cors = require('cors');
const helmet = require('helmet');
const rateLimit = require('express-rate-limit');
const compression = require('compression');

const app = express();
const PORT = process.env.PORT || 3000;

// Middleware
// Trust the first proxy (Render.com)
app.set('trust proxy', 1);
app.use(helmet({
    contentSecurityPolicy: {
        directives: {
            defaultSrc: ["'self'"],
            styleSrc: ["'self'", "'unsafe-inline'", "https://cdn.tailwindcss.com", "https://fonts.googleapis.com"],
            fontSrc: ["'self'", "https://fonts.gstatic.com"],
            scriptSrc: ["'self'", "'unsafe-inline'", "https://cdn.tailwindcss.com"],
            scriptSrcAttr: ["'unsafe-inline'"], // Inline event handler'lar için gerekli
            imgSrc: ["'self'", "data:", "https:"],
            connectSrc: ["'self'"],
            frameSrc: ["'self'"]
        }
    }
}));
app.use(cors());
app.use(compression());
app.use(express.json({ limit: '10mb' }));
app.use(express.static('public'));

// Rate limiting
const limiter = rateLimit({
    windowMs: 15 * 60 * 1000, // 15 minutes
    max: 100, // limit each IP to 100 requests per windowMs
    message: 'Too many requests from this IP, please try again later.'
});
app.use('/api/', limiter);

// Global Instagram session
let instagramSession = null;

// Default values
const DEFAULT_THREAD_ID = "340282366841710301281156982018321100464";
const INSTAGRAM_BASE = "https://i.instagram.com/api/v1";

/**
 * Initialize Instagram session with headers from token.json
 */
async function initInstagramSession() {
    if (instagramSession) return instagramSession;
    
    try {
        const tokenData = await loadHeaders();
        if (!tokenData || Object.keys(tokenData).length === 0) {
            console.warn("Warning: Could not load headers from token.json");
            return null;
        }
        
        // Create axios instance with default config
        instagramSession = axios.create({
            timeout: 45000,
            headers: tokenData
        });
        
        // Add request interceptor for additional headers
        instagramSession.interceptors.request.use((config) => {
            config.headers = {
                ...config.headers,
                'Accept': 'application/json, text/plain, */*',
                'Accept-Encoding': 'gzip, deflate, br',
                'Accept-Language': 'tr-TR,tr;q=0.9,en;q=0.8',
                'Cache-Control': 'no-cache',
                'Connection': 'keep-alive',
                'DNT': '1',
                'Pragma': 'no-cache',
                'Sec-Fetch-Dest': 'empty',
                'Sec-Fetch-Mode': 'cors',
                'Sec-Fetch-Site': 'same-origin',
                'X-Requested-With': 'XMLHttpRequest'
            };
            return config;
        });
        
        return instagramSession;
    } catch (error) {
        console.error("Error initializing Instagram session:", error);
        return null;
    }
}

/**
 * Load headers from token.json file
 */
async function loadHeaders(headersJsonPath = null) {
    try {
        // Prefer TOKEN_JSON from environment (Render)
        let headers = {};
        if (process.env.TOKEN_JSON) {
            try {
                headers = JSON.parse(process.env.TOKEN_JSON);
            } catch (e) {
                console.warn('Warning: TOKEN_JSON env is not valid JSON');
            }
        }

        // Fallback to file on disk
        if (!headers || Object.keys(headers).length === 0) {
            const filePath = headersJsonPath || 'token.json';
            const content = await fs.readFile(filePath, 'utf8');
            headers = JSON.parse(content);
        }
        
        // Normalize headers
        const normalized = {};
        for (const [key, value] of Object.entries(headers)) {
            normalized[key.trim()] = String(value);
        }
        
        // Check required headers
        const requiredHeaders = ['authorization', 'user-agent'];
        for (const header of requiredHeaders) {
            const val = normalized[header] || normalized[header.replace('-', '')];
            if (!val || val.includes('REPLACE_ME')) {
                console.warn(`Warning: header '${header}' is missing or placeholder`);
            }
        }
        
        return normalized;
    } catch (error) {
        if (error.code === 'ENOENT') {
            console.warn(`Warning: ${headersJsonPath || 'token.json'} file not found`);
        } else {
            console.error(`Error loading headers:`, error);
        }
        return {};
    }
}

/**
 * Convert datetime to epoch microseconds
 */
function toEpochMicroseconds(dt) {
    if (!dt.tz()) {
        dt = dt.tz('UTC');
    }
    return Math.floor(dt.valueOf() * 1000);
}

/**
 * Convert epoch microseconds to datetime
 */
function fromEpochMicroseconds(us, tz) {
    const sec = us / 1000000.0;
    const dt = moment.unix(sec).tz('UTC');
    if (tz) {
        return dt.tz(tz);
    }
    return dt;
}

/**
 * Compute day bounds for target date
 */
function computeDayBounds(targetDateStr, tzName = 'Europe/Istanbul') {
    try {
        const tz = moment.tz.zone(tzName) ? tzName : 'UTC';
        const [year, month, day] = targetDateStr.split('-').map(Number);
        // Month is 0-indexed in moment arrays
        const startLocal = moment.tz([year, month - 1, day, 0, 0, 0, 0], tz);
        // End of the same day
        const endLocal = startLocal.clone().endOf('day');
        
        // Convert to UTC microseconds
        const startUtcUs = toEpochMicroseconds(startLocal.utc());
        const endUtcUs = toEpochMicroseconds(endLocal.utc());
        
        return { startUtcUs, endUtcUs, tz };
    } catch (error) {
        throw new Error('target-date must be in YYYY-MM-DD format');
    }
}

/**
 * Build permalink for media
 */
function buildPermalink(media) {
    const code = media?.code;
    if (!code) return null;
    
    const productType = media?.product_type;
    if (productType === 'clips') {
        return `https://www.instagram.com/reel/${code}/`;
    }
    return `https://www.instagram.com/p/${code}/`;
}

/**
 * Username resolver class
 */
class UsernameResolver {
    constructor(session) {
        this.session = session;
        this.cache = new Map();
    }
    
    async resolve(userId) {
        if (!userId) return null;
        if (this.cache.has(userId)) return this.cache.get(userId);
        
        try {
            const url = `${INSTAGRAM_BASE}/users/${userId}/info/`;
            const response = await this.session.get(url);
            
            if (response.status === 200) {
                const username = response.data?.user?.username;
                if (username) {
                    this.cache.set(userId, username);
                    return username;
                }
            }
        } catch (error) {
            console.error(`Error resolving username for ${userId}:`, error.message);
        }
        
        return null;
    }
}

/**
 * Fetch page from Instagram API
 */
async function fetchPage(session, threadId, limit = 20, maxTimestamp = null) {
    try {
        const params = {
            media_type: 'media_shares',
            limit: String(limit)
        };
        
        if (maxTimestamp !== null) {
            params.max_timestamp = String(maxTimestamp);
        }
        
        const url = `${INSTAGRAM_BASE}/direct_v2/threads/${threadId}/media/`;
        const response = await session.get(url, { params });
        
        if (response.status === 429) {
            return { data: null, error: 'rate_limited' };
        }
        
        if (response.status !== 200) {
            return { data: null, error: `http_${response.status}` };
        }
        
        return { data: response.data, error: null };
    } catch (error) {
        if (error.response) {
            if (error.response.status === 429) {
                return { data: null, error: 'rate_limited' };
            }
            return { data: null, error: `http_${error.response.status}` };
        }
        return { data: null, error: `request_error: ${error.message}` };
    }
}

// Routes
app.get('/', async (req, res) => {
    try {
        let threads = {};
        
        try {
            const threadsData = await fs.readFile('threads_id.json', 'utf8');
            const threadsJson = JSON.parse(threadsData);
            
            // Convert to new format if needed
            for (const [key, value] of Object.entries(threadsJson)) {
                if (typeof value === 'object') {
                    threads[key] = {
                        id: value.id,
                        name: value.name
                    };
                } else {
                    threads[key] = {
                        id: value,
                        name: key.replace(/[_-]/g, ' ').replace(/\b\w/g, l => l.toUpperCase())
                    };
                }
            }
        } catch (error) {
            // Fallback to default
            threads = {
                "zirveyorum1": {
                    id: DEFAULT_THREAD_ID,
                    name: 'Zirve Yorum 1 Grubu'
                }
            };
        }
        
        res.render('index', { threads });
    } catch (error) {
        console.error('Error loading index:', error);
        res.status(500).send('Internal Server Error');
    }
});

app.post('/api/fetch_media', async (req, res) => {
    try {
        const { target_date, thread_id = DEFAULT_THREAD_ID } = req.body;
        
        if (!target_date) {
            return res.status(400).json({ error: 'Target date is required' });
        }
        
        // Validate date format
        if (!/^\d{4}-\d{2}-\d{2}$/.test(target_date)) {
            return res.status(400).json({ error: 'Invalid date format. Use YYYY-MM-DD' });
        }
        
        // Load threads to get display name
        let threadsData = {};
        try {
            const threadsContent = await fs.readFile('threads_id.json', 'utf8');
            threadsData = JSON.parse(threadsContent);
        } catch (error) {
            console.warn('Could not load threads data:', error.message);
        }
        
        // Initialize session
        const session = await initInstagramSession();
        if (!session) {
            return res.status(500).json({ error: 'Failed to initialize Instagram session' });
        }
        
        // Compute day bounds
        const { startUtcUs, endUtcUs, tz } = computeDayBounds(target_date, 'Europe/Istanbul');
        
        // Initialize username resolver
        const resolver = new UsernameResolver(session);
        
        const results = [];
        let maxTs = null;
        let pagesFetched = 0;
        const maxPages = 50; // Limit for web interface
        
        while (pagesFetched < maxPages) {
            const { data, error } = await fetchPage(session, thread_id, 20, maxTs);
            
            if (error === 'rate_limited') {
                return res.status(429).json({ error: 'Rate limited by Instagram. Please try again later.' });
            }
            
            if (error) {
                console.error('Instagram API Error:', error);
                if (error.includes('http_400')) {
                    return res.status(400).json({ error: 'HTTP 400 Error: Instagram API request failed. This might be due to invalid headers. Please check your token.json file.' });
                } else if (error.includes('http_403')) {
                    return res.status(403).json({ error: 'HTTP 403 Error: Access forbidden. This might be due to invalid authorization.' });
                } else if (error.includes('http_429')) {
                    return res.status(429).json({ error: 'HTTP 429 Error: Rate limited by Instagram. Please try again later.' });
                } else {
                    return res.status(500).json({ error: `Error fetching data: ${error}` });
                }
            }
            
            pagesFetched++;
            const items = data?.items || [];
            
            if (!items.length) break;
            
            const pageTimestamps = [];
            
            for (const item of items) {
                try {
                    const tsUs = parseInt(item.timestamp);
                    pageTimestamps.push(tsUs);
                    
                    if (startUtcUs <= tsUs && tsUs <= endUtcUs) {
                        const media = item.media || {};
                        const permalink = buildPermalink(media);
                        const senderId = String(item.sender_id || '');
                        
                        // Get sharer username
                        const sharerUsername = await resolver.resolve(senderId) || 'Unknown';
                        
                        // Get original post creator info
                        const originalCreator = media.user || {};
                        const originalUsername = originalCreator.username || 'Unknown';
                        
                        // Format timestamp
                        const shareTime = fromEpochMicroseconds(tsUs, tz);
                        const shareTimeStr = shareTime.format('HH:mm:ss');
                        
                        // Determine media type icon and color
                        const mediaType = media.media_type || '';
                        const productType = media.product_type || '';
                        
                        let mediaIcon, mediaColor;
                        if (productType === 'clips') {
                            mediaIcon = '🎬';
                            mediaColor = 'text-purple-400';
                        } else if (mediaType === '8') { // Carousel
                            mediaIcon = '🖼️';
                            mediaColor = 'text-blue-400';
                        } else if (mediaType === '2') { // Video
                            mediaIcon = '📹';
                            mediaColor = 'text-red-400';
                        } else {
                            mediaIcon = '📷';
                            mediaColor = 'text-green-400';
                        }
                        
                        results.push({
                            permalink: permalink || '',
                            sharer_username: sharerUsername,
                            original_username: originalUsername,
                            sender_id: senderId,
                            share_time: shareTimeStr,
                            product_type: productType,
                            media_type: mediaType,
                            media_icon: mediaIcon,
                            media_color: mediaColor,
                            has_permalink: Boolean(permalink)
                        });
                    }
                } catch (error) {
                    console.warn('Error processing item:', error.message);
                    continue;
                }
            }
            
            if (!pageTimestamps.length) break;
            
            const oldestTs = Math.min(...pageTimestamps);
            if (oldestTs > startUtcUs) {
                maxTs = oldestTs - 1;
                // Small delay for web interface
                await new Promise(resolve => setTimeout(resolve, 500));
                continue;
            } else {
                break;
            }
        }
        
        // Remove duplicates
        const seen = new Set();
        const uniqueResults = results.filter(r => {
            const key = `${r.permalink}-${r.sender_id}`;
            if (seen.has(key)) return false;
            seen.add(key);
            return true;
        });
        
        // Get group display name
        let groupName = 'Bilinmeyen Grup';
        for (const [key, value] of Object.entries(threadsData)) {
            if (typeof value === 'object' && value.id === thread_id) {
                groupName = value.name || key;
                break;
            } else if (value === thread_id) {
                groupName = key.replace(/[_-]/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
                break;
            }
        }
        
        res.json({
            success: true,
            results: uniqueResults,
            total_count: uniqueResults.length,
            date: target_date,
            pages_fetched: pagesFetched,
            group_name: groupName
        });
        
    } catch (error) {
        console.error('Unexpected error in fetch_media:', error);
        res.status(500).json({ error: `Unexpected error: ${error.message}` });
    }
});

app.get('/admin', (req, res) => {
    res.render('admin');
});

app.get('/api/admin/token-info', async (req, res) => {
    try {
        const tokenData = await loadHeaders();
        res.json({ success: true, token: tokenData });
    } catch (error) {
        res.json({ success: false, error: error.message });
    }
});

app.post('/api/admin/update-token', async (req, res) => {
    try {
        const { curl_command } = req.body;
        
        if (!curl_command) {
            return res.json({ success: false, error: 'Curl komutu boş olamaz' });
        }
        
        // Parse curl command to extract headers
        const headers = parseCurlHeaders(curl_command);
        
        if (!headers || Object.keys(headers).length === 0) {
            return res.json({ success: false, error: 'Curl komutundan header çıkarılamadı' });
        }
        
        // Load existing token.json
        let existingToken = {};
        try {
            const content = await fs.readFile('token.json', 'utf8');
            if (content.trim()) {
                existingToken = JSON.parse(content);
            }
        } catch (error) {
            // File doesn't exist or is invalid, start with empty object
        }
        
        // Update only specific headers from curl command, preserve others
        const allowedHeaders = [
            'x-ig-app-locale', 'x-ig-device-locale', 'x-ig-mapped-locale',
            'x-bloks-version-id', 'x-ig-www-claim', 'x-ig-device-id',
            'x-ig-family-device-id', 'x-ig-android-id', 'x-ig-timezone-offset',
            'x-ig-client-endpoint', 'x-fb-connection-type', 'x-ig-connection-type',
            'x-ig-capabilities', 'x-ig-app-id', 'user-agent', 'accept-language',
            'authorization', 'ig-u-ds-user-id', 'ig-intended-user-id'
        ];
        
        // Only update allowed headers
        for (const [key, value] of Object.entries(headers)) {
            if (allowedHeaders.includes(key.toLowerCase())) {
                existingToken[key.toLowerCase()] = value;
            }
        }
        
        // Save updated token.json
        await fs.writeFile('token.json', JSON.stringify(existingToken, null, 4), 'utf8');
        
        res.json({
            success: true,
            message: `${Object.keys(headers).length} header başarıyla güncellendi`
        });
        
    } catch (error) {
        res.json({ success: false, error: `Güncelleme hatası: ${error.message}` });
    }
});

app.get('/api/health', (req, res) => {
    res.json({ 
        status: 'healthy', 
        timestamp: new Date().toISOString(),
        version: '1.0.0',
        runtime: 'Node.js'
    });
});

app.get('/api/test-instagram', async (req, res) => {
    try {
        const session = await initInstagramSession();
        
        if (!session) {
            return res.json({
                status: 'error',
                error: 'Failed to initialize Instagram session',
                headers_count: 0
            });
        }
        
        // Test with a simple request
        const testUrl = "https://i.instagram.com/api/v1/users/web_profile_info/?username=instagram";
        const response = await session.get(testUrl);
        
        res.json({
            status: 'success',
            instagram_status: response.status,
            headers_count: Object.keys(session.defaults.headers).length,
            user_agent: session.defaults.headers['User-Agent'] || 'Not set',
            authorization: session.defaults.headers['Authorization'] ? 'Set' : 'Not set'
        });
    } catch (error) {
        res.json({
            status: 'error',
            error: error.message,
            headers_count: 0
        });
    }
});

/**
 * Parse curl command and extract headers
 */
function parseCurlHeaders(curlCommand) {
    const headers = {};
    
    // Remove the URL part at the end
    const cleanCommand = curlCommand.replace(/'https:\/\/[^']*'$/, '');
    
    // Find all -H patterns
    const headerPattern = /-H\s*['"]([^'"]+)['"]/g;
    let match;
    
    while ((match = headerPattern.exec(cleanCommand)) !== null) {
        const headerLine = match[1];
        if (headerLine.includes(':')) {
            const [key, ...valueParts] = headerLine.split(':');
            const value = valueParts.join(':').trim();
            headers[key.trim()] = value;
        }
    }
    
    return headers;
}

// Set view engine
app.set('view engine', 'ejs');
app.set('views', path.join(__dirname, 'views'));

// Error handling middleware
app.use((err, req, res, next) => {
    console.error('Unhandled error:', err);
    res.status(500).json({ error: 'Internal Server Error' });
});

// 404 handler
app.use((req, res) => {
    res.status(404).json({ error: 'Not Found' });
});

// Start server
app.listen(PORT, () => {
    console.log(`🚀 Instagram Direct Media Viewer (Node.js) running on port ${PORT}`);
    console.log(`📱 Open http://localhost:${PORT} in your browser`);
    console.log(`🔧 Admin panel: http://localhost:${PORT}/admin`);
});

module.exports = app;
