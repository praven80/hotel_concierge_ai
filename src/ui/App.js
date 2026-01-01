import React, { useState, useEffect, useRef } from 'react';
import { LiveKitRoom, AudioConference, useRoomContext } from '@livekit/components-react';
import '@livekit/components-styles';
import '@cloudscape-design/global-styles/index.css';
import './App.css';
import axios from 'axios';
import {
  AppLayout,
  Container,
  Header,
  SpaceBetween,
  Button,
  FormField,
  Input,
  Box,
  Alert,
  ContentLayout,
  Cards,
  StatusIndicator
} from '@cloudscape-design/components';

const WS_URL = process.env.REACT_APP_LIVEKIT_SERVER_URL || "wss://livekit.drishtic.ai";
const API_URL = process.env.REACT_APP_API_URL || "http://localhost:8000";

function App() {
  // Authentication state
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [accessToken, setAccessToken] = useState(null);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isLoggingIn, setIsLoggingIn] = useState(false);
  const [loginError, setLoginError] = useState(null);
  const [showLogin, setShowLogin] = useState(false);
  
  // Session state
  const [token, setToken] = useState(null);
  const [roomName, setRoomName] = useState('');
  const [guestName, setGuestName] = useState('');
  const [isJoining, setIsJoining] = useState(false);
  const [error, setError] = useState(null);
  const [showSummary, setShowSummary] = useState(false);
  const [, setSummary] = useState(null);
  const [sessionId, setSessionId] = useState(null);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [transcriptData, setTranscriptData] = useState(null);
  const [metadataData, setMetadataData] = useState(null);
  const [pdfUrl, setPdfUrl] = useState(null);
  const [viewMode, setViewMode] = useState(null);
  const roomConnectedRef = useRef(false);
  const [cameraEnabled, setCameraEnabled] = useState(true);

  const handleLogin = async () => {
    if (!username.trim() || !password.trim()) {
      setLoginError('Please enter username and password');
      return;
    }

    setIsLoggingIn(true);
    setLoginError(null);

    try {
      const response = await axios.post(`${API_URL}/auth/login`, {
        username: username,
        password: password
      });

      setAccessToken(response.data.access_token);
      setIsAuthenticated(true);
      setGuestName(username); // Use username as guest name
      setShowLogin(false);
    } catch (err) {
      setLoginError(err.response?.data?.detail || 'Login failed. Please check your credentials.');
      console.error('Login error:', err);
    } finally {
      setIsLoggingIn(false);
    }
  };

  const handleLogout = () => {
    setIsAuthenticated(false);
    setAccessToken(null);
    setUsername('');
    setPassword('');
    setGuestName('');
    resetSession();
  };

  const generateToken = async () => {
    // Prevent duplicate token generation if already connected
    if (token) {
      console.log('⚠️  Token already exists, skipping duplicate generation');
      return;
    }

    if (!guestName.trim()) {
      setError('Please enter your name');
      return;
    }

    setIsJoining(true);
    setError(null);

    try {
      const headers = {};
      if (accessToken) {
        headers['Authorization'] = `Bearer ${accessToken}`;
      }

      console.log('🔄 Generating new token and agent session...');
      const response = await axios.post(`${API_URL}/generate-token`, {
        participant_name: guestName,
        room_name: roomName || `concierge-${Date.now()}`,
        agent_type: 'agentcore'
      }, { headers });

      setToken(response.data.token);
      setRoomName(response.data.room_name);
      setSessionId(response.data.session_id);
      console.log('✅ Token generated, session:', response.data.session_id);
    } catch (err) {
      setError('Failed to connect. Please try again.');
      console.error('Token generation error:', err);
      setIsJoining(false);
    }
  };

  const handleDisconnect = async () => {
    // Session ID is already set from token generation, no need to fetch
    setShowSummary(true);
  };

  const fetchSummary = async () => {
    if (!sessionId) {
      alert('Session ID not available. Please wait.');
      return;
    }
    try {
      const response = await axios.get(`${API_URL}/summary/${sessionId}`);
      setPdfUrl(response.data.pdf_url);
      setSummary(response.data);
      setViewMode('summary');
    } catch (err) {
      console.error('Failed to fetch summary:', err);
      alert(err.response?.data?.detail || 'Summary not ready yet. Please wait a moment and try again.');
    }
  };

  const fetchTranscript = async () => {
    if (!sessionId) {
      alert('Session ID not available. Please wait.');
      return;
    }
    try {
      const response = await axios.get(`${API_URL}/transcript/${sessionId}`);
      setTranscriptData(response.data);
      setViewMode('transcript');
    } catch (err) {
      console.error('Failed to fetch transcript:', err);
      alert(err.response?.data?.detail || 'Transcript not found.');
    }
  };

  const fetchMetadata = async () => {
    if (!sessionId) {
      alert('Session ID not available. Please wait.');
      return;
    }
    try {
      const response = await axios.get(`${API_URL}/metadata/${sessionId}`);
      setMetadataData(response.data);
      setViewMode('metadata');
    } catch (err) {
      console.error('Failed to fetch metadata:', err);
      alert(err.response?.data?.detail || 'Metadata not found.');
    }
  };

  const resetSession = () => {
    setToken(null);
    if (!isAuthenticated) {
      setGuestName('');
    }
    setRoomName('');
    setIsJoining(false);
    setShowSummary(false);
    setSummary(null);
    setSessionId(null);
  };

  const GuestVideo = () => {
    const room = useRoomContext();
    const videoStreamRef = useRef(null);
    const listenersAttachedRef = useRef(false);

    useEffect(() => {
      if (!room) return;

      const setupVideo = async () => {
        try {
          const stream = await navigator.mediaDevices.getUserMedia({ video: cameraEnabled, audio: true });
          videoStreamRef.current = stream;
          const videoElement = document.getElementById('guest-video');
          if (videoElement && cameraEnabled) {
            videoElement.srcObject = stream;
          }
        } catch (err) {
          console.error('Failed to get video stream:', err);
        }
      };
      setupVideo();

      // Setup event listeners only once per room instance
      if (listenersAttachedRef.current) {
        console.log('Event listeners already attached, skipping');
        return;
      }

      console.log('Setting up event listeners for room');
      listenersAttachedRef.current = true;

      const handleDataReceived = (payload, participant, kind) => {
        try {
          const decoder = new TextDecoder();
          const text = decoder.decode(payload);
          const data = JSON.parse(text);
          if (data.type === 'session_id') {
            setSessionId(data.session_id);
            console.log('Session ID received:', data.session_id);
          }
        } catch (e) {
          console.error('Error parsing data:', e);
        }
      };

      const handleTrackSubscribed = (track, publication, participant) => {
        console.log('Track subscribed:', track.kind, 'from', participant.identity);
        if (track.kind === 'audio' && participant.identity === 'agentcore-agent') {
          track.on('audioPlaybackStarted', () => {
            console.log('Agent started speaking');
            setIsSpeaking(true);
          });
          track.on('audioPlaybackFailed', () => {
            console.log('Agent stopped speaking (failed)');
            setIsSpeaking(false);
          });
          track.on('ended', () => {
            console.log('Agent audio track ended');
            setIsSpeaking(false);
          });
        }
      };

      const handleActiveSpeakersChanged = (speakers) => {
        const agentSpeaking = speakers.some(s => s.identity === 'agentcore-agent');
        console.log('Active speakers changed, agent speaking:', agentSpeaking);
        setIsSpeaking(agentSpeaking);
      };

      room.on('data', handleDataReceived);
      room.on('trackSubscribed', handleTrackSubscribed);
      room.on('activeSpeakersChanged', handleActiveSpeakersChanged);

      return () => {
        console.log('Cleaning up GuestVideo component');
        if (videoStreamRef.current) {
          videoStreamRef.current.getTracks().forEach(track => track.stop());
        }
        // Reset the flag when component unmounts
        listenersAttachedRef.current = false;
      };
    }, [room, cameraEnabled]);

    // Handle camera toggle
    useEffect(() => {
      if (!videoStreamRef.current) return;

      const videoTracks = videoStreamRef.current.getVideoTracks();
      videoTracks.forEach(track => {
        track.enabled = cameraEnabled;
      });

      const videoElement = document.getElementById('guest-video');
      if (videoElement && !cameraEnabled) {
        videoElement.srcObject = null;
      } else if (videoElement && cameraEnabled) {
        videoElement.srcObject = videoStreamRef.current;
      }
    }, [cameraEnabled]);

    return null;
  };

  if (showSummary) {
    return (
      <AppLayout
        navigationHide
        toolsHide
        content={
          <ContentLayout
            header={
              <Header variant="h1">
                Session Complete
              </Header>
            }
          >
            <SpaceBetween size="l">
              <Container>
                <SpaceBetween size="m">
                  <Box variant="h2">Thank you, {guestName}!</Box>
                  {sessionId && (
                    <Box variant="small" color="text-status-inactive">
                      Session ID: {sessionId}
                    </Box>
                  )}
                  <SpaceBetween size="s" direction="horizontal">
                    <Button 
                      variant={viewMode === 'summary' ? 'primary' : 'normal'} 
                      onClick={fetchSummary} 
                      disabled={!sessionId}
                    >
                      Itinerary PDF
                    </Button>
                    <Button 
                      variant={viewMode === 'transcript' ? 'primary' : 'normal'}
                      onClick={fetchTranscript} 
                      disabled={!sessionId}
                    >
                      Transcript
                    </Button>
                    <Button 
                      variant={viewMode === 'metadata' ? 'primary' : 'normal'}
                      onClick={fetchMetadata} 
                      disabled={!sessionId}
                    >
                      Metadata
                    </Button>
                  </SpaceBetween>
                </SpaceBetween>
              </Container>

              {viewMode === 'transcript' && transcriptData && (
                <Container header={<Header variant="h2">Conversation Transcript</Header>}>
                  <SpaceBetween size="m">
                    <Box variant="p">
                      <strong>Guest:</strong> {transcriptData.guest_name}<br/>
                      <strong>Duration:</strong> {Math.round(transcriptData.duration_seconds / 60)} minutes<br/>
                      <strong>Messages:</strong> {transcriptData.transcript?.messages?.length || 0}
                    </Box>
                    <div style={{maxHeight: '500px', overflow: 'auto', padding: '10px', background: '#f5f5f5', borderRadius: '8px'}}>
                      {transcriptData.transcript?.messages?.map((msg, idx) => (
                        <div key={idx} style={{
                          marginBottom: '15px',
                          padding: '10px',
                          background: msg.role === 'USER' ? '#e3f2fd' : '#f3e5f5',
                          borderRadius: '8px',
                          borderLeft: `4px solid ${msg.role === 'USER' ? '#2196f3' : '#9c27b0'}`
                        }}>
                          <strong style={{color: msg.role === 'USER' ? '#1976d2' : '#7b1fa2'}}>
                            {msg.role === 'USER' ? 'Guest' : 'Aria'}:
                          </strong>
                          <div style={{marginTop: '5px'}}>{msg.content}</div>
                        </div>
                      ))}
                    </div>
                  </SpaceBetween>
                </Container>
              )}

              {viewMode === 'metadata' && metadataData && (
                <Container header={<Header variant="h2">Session Metadata</Header>}>
                  <SpaceBetween size="s">
                    <Box variant="p"><strong>Session ID:</strong> {metadataData.session_id}</Box>
                    <Box variant="p"><strong>Guest Name:</strong> {metadataData.guest_name}</Box>
                    <Box variant="p"><strong>Start Time:</strong> {new Date(metadataData.start_time).toLocaleString()}</Box>
                    <Box variant="p"><strong>End Time:</strong> {new Date(metadataData.end_time).toLocaleString()}</Box>
                    <Box variant="p"><strong>Duration:</strong> {Math.round(metadataData.duration_seconds / 60)} minutes ({metadataData.duration_seconds} seconds)</Box>
                    <Box variant="p"><strong>Message Count:</strong> {metadataData.message_count}</Box>
                    <Box variant="p"><strong>Source:</strong> {metadataData.source}</Box>
                  </SpaceBetween>
                </Container>
              )}

              {viewMode === 'summary' && pdfUrl && (
                <Container header={<Header variant="h2">Personalized Itinerary</Header>}>
                  <iframe 
                    src={pdfUrl} 
                    style={{
                      width: '100%', 
                      height: '800px', 
                      border: '1px solid #ddd',
                      borderRadius: '8px'
                    }}
                    title="Itinerary PDF"
                  />
                </Container>
              )}

              <Button onClick={resetSession} fullWidth>Start New Session</Button>
            </SpaceBetween>
          </ContentLayout>
        }
      />
    );
  }

  if (token) {
    return (
      <AppLayout
        navigationHide
        toolsHide
        content={
          <ContentLayout
            header={
              <Header
                variant="h1"
                actions={
                  <Button onClick={handleDisconnect} variant="primary">
                    End Session
                  </Button>
                }
              >
                AI Hotel Concierge
              </Header>
            }
          >
            <LiveKitRoom 
              audio={true} 
              video={true} 
              token={token} 
              serverUrl={WS_URL} 
              connect={true}
              onDisconnected={(reason) => {
                console.log('🔴 LiveKit disconnected, reason:', reason);
                handleDisconnect();
              }}
              onError={(error) => {
                console.error('🔴 LiveKit error:', error);
              }}
            >
              <GuestVideo />
              <SpaceBetween size="l">
                <Container>
                  <SpaceBetween size="m">
                    <Box variant="p">
                      <StatusIndicator type="info">Guest: {guestName}</StatusIndicator>
                    </Box>
                  </SpaceBetween>
                </Container>
                
                <div className='video-panels'>
                  <Container 
                    header={
                      <Header 
                        variant="h2"
                        actions={
                          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                            <span style={{ fontSize: '14px', color: '#545b64' }}>Camera</span>
                            <label className="toggle-switch">
                              <input 
                                type="checkbox" 
                                checked={cameraEnabled}
                                onChange={(e) => setCameraEnabled(e.target.checked)}
                              />
                              <span className="toggle-slider"></span>
                            </label>
                          </div>
                        }
                      >
                        You
                      </Header>
                    }
                  >
                    {cameraEnabled ? (
                      <video id='guest-video' autoPlay playsInline muted className="video-element" />
                    ) : (
                      <div className='guest-placeholder-container'>
                        <div className='guest-avatar-wrapper pulse'>
                          <div className='guest-avatar-circle'>
                            <svg viewBox="0 0 100 100" className="guest-avatar-svg">
                              <defs>
                                <linearGradient id="avatarGradient" x1="0%" y1="0%" x2="100%" y2="100%">
                                  <stop offset="0%" style={{stopColor: '#ffffff', stopOpacity: 0.9}} />
                                  <stop offset="100%" style={{stopColor: '#e3f2fd', stopOpacity: 0.8}} />
                                </linearGradient>
                              </defs>
                              <circle cx="50" cy="35" r="18" fill="url(#avatarGradient)" />
                              <path d="M 20 75 Q 20 55 50 55 Q 80 55 80 75 L 80 85 Q 80 90 75 90 L 25 90 Q 20 90 20 85 Z" fill="url(#avatarGradient)" />
                            </svg>
                          </div>
                        </div>
                      </div>
                    )}
                  </Container>
                  
                  <Container header={<Header variant="h2">Aria - AI Concierge</Header>}>
                    <div className='aws-logo-container'>
                      <img 
                        src='https://upload.wikimedia.org/wikipedia/commons/9/93/Amazon_Web_Services_Logo.svg' 
                        alt='AWS' 
                        className={`aws-logo ${isSpeaking ? 'speaking' : 'pulse'}`} 
                      />
                    </div>
                  </Container>
                </div>
              </SpaceBetween>
              <div style={{display: 'none'}}>
                <AudioConference />
              </div>
            </LiveKitRoom>
          </ContentLayout>
        }
      />
    );
  }

  // Login Screen
  if (showLogin) {
    return (
      <AppLayout
        navigationHide
        toolsHide
        content={
          <ContentLayout
            header={
              <Header
                variant="h1"
                description="Secure access to your personalized concierge"
              >
                AI Hotel Concierge - Login
              </Header>
            }
          >
            <SpaceBetween size="l">
              <Container>
                <SpaceBetween size="m">
                  <Box variant="h2">Sign In</Box>
                  <Box variant="p">
                    Please sign in to access your personalized concierge experience.
                  </Box>

                  <FormField label="Username">
                    <Input
                      value={username}
                      onChange={({ detail }) => setUsername(detail.value)}
                      placeholder="Enter username"
                      onKeyDown={(e) => e.detail.key === 'Enter' && document.getElementById('password-input').focus()}
                    />
                  </FormField>

                  <FormField label="Password">
                    <Input
                      id="password-input"
                      value={password}
                      onChange={({ detail }) => setPassword(detail.value)}
                      placeholder="Enter password"
                      type="password"
                      onKeyDown={(e) => e.detail.key === 'Enter' && handleLogin()}
                    />
                  </FormField>

                  {loginError && (
                    <Alert type="error" dismissible onDismiss={() => setLoginError(null)}>
                      {loginError}
                    </Alert>
                  )}

                  <SpaceBetween size="s" direction="horizontal">
                    <Button 
                      onClick={handleLogin} 
                      disabled={isLoggingIn}
                      variant="primary"
                    >
                      {isLoggingIn ? 'Signing in...' : 'Sign In'}
                    </Button>
                    <Button onClick={() => setShowLogin(false)}>
                      Continue as Guest
                    </Button>
                  </SpaceBetween>

                  <Alert type="info">
                    <Box variant="h3">Demo Credentials:</Box>
                    <ul>
                      <li><strong>John Thompson:</strong> john.thompson / JohnPass123!</li>
                      <li><strong>Adam Martinez:</strong> adam.martinez / AdamPass123!</li>
                    </ul>
                  </Alert>
                </SpaceBetween>
              </Container>
            </SpaceBetween>
          </ContentLayout>
        }
      />
    );
  }

  return (
    <AppLayout
      navigationHide
      toolsHide
      content={
        <ContentLayout
          header={
            <Header
              variant="h1"
              description="Powered by Amazon Nova Sonic and LiveKit"
              actions={
                isAuthenticated ? (
                  <SpaceBetween size="s" direction="horizontal">
                    <StatusIndicator type="success">
                      Signed in as {username}
                    </StatusIndicator>
                    <Button onClick={handleLogout}>Sign Out</Button>
                  </SpaceBetween>
                ) : (
                  <SpaceBetween size="s" direction="horizontal">
                    <StatusIndicator type="warning">
                      Not signed in
                    </StatusIndicator>
                    <Button onClick={() => setShowLogin(true)} variant="primary">
                      Sign In
                    </Button>
                  </SpaceBetween>
                )
              }
            >
              AI Hotel Concierge
            </Header>
          }
        >
          <SpaceBetween size="l">
            {!isAuthenticated && (
              <Alert
                type="info"
                header="Sign in for a personalized experience"
                action={
                  <Button onClick={() => setShowLogin(true)} variant="primary">
                    Sign In Now
                  </Button>
                }
              >
                Get personalized recommendations and save your conversation history by signing in with your account.
              </Alert>
            )}
            
            <Container>
              <SpaceBetween size="m">
                {isAuthenticated && (
                  <Alert type="success">
                    Welcome back, {username}! Your session will be personalized based on your preferences.
                  </Alert>
                )}
                <Box variant="h2">Welcome to Your Personal Concierge</Box>
                <Box variant="p">
                  I'm Aria, your AI concierge assistant. I can help you plan your stay with personalized recommendations for:
                </Box>
                
                <Cards
                  cardDefinition={{
                    header: item => item.name,
                    sections: [
                      {
                        id: "description",
                        content: item => item.description
                      }
                    ]
                  }}
                  items={[
                    { name: "🍽️ Dining", description: "Restaurant recommendations and reservations" },
                    { name: "🎭 Activities", description: "Local attractions and entertainment" },
                    { name: "🚗 Transportation", description: "Getting around the city" },
                    { name: "💆 Spa & Wellness", description: "Relaxation and wellness services" }
                  ]}
                  cardsPerRow={[{ cards: 2 }]}
                />
                
                <div style={{ display: 'flex', gap: '12px', alignItems: 'flex-end', justifyContent: 'space-between' }}>
                  <div style={{ width: '75%' }}>
                    <FormField label="Your Name">
                      <Input
                        value={guestName}
                        onChange={({ detail }) => setGuestName(detail.value)}
                        placeholder="Enter your name"
                        onKeyDown={(e) => e.detail.key === 'Enter' && generateToken()}
                        disabled={isAuthenticated}
                      />
                    </FormField>
                  </div>
                  <Button 
                    onClick={generateToken} 
                    disabled={isJoining}
                    variant="primary"
                  >
                    {isJoining ? 'Connecting...' : 'Start Concierge Session'}
                  </Button>
                </div>

                {!isAuthenticated && (
                  <Box variant="p" color="text-status-info">
                    💡 <strong>Tip:</strong> Sign in for a personalized experience with saved preferences and conversation history.
                  </Box>
                )}

                {error && (
                  <Alert type="error" dismissible onDismiss={() => setError(null)}>
                    {error}
                  </Alert>
                )}

                <Alert type="info">
                  <Box variant="h3">Before you begin:</Box>
                  <ul>
                    <li>Ensure your camera and microphone are working</li>
                    <li>Find a quiet place for the conversation</li>
                    <li>Speak clearly and naturally</li>
                    <li>Keep the conversation active - the session may timeout after extended silence</li>
                  </ul>
                </Alert>
              </SpaceBetween>
            </Container>
          </SpaceBetween>
        </ContentLayout>
      }
    />
  );
}

export default App;
