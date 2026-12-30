// Signaling regression tests with mocked browser APIs; no audio playback.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const html = fs.readFileSync(require('node:path').join(__dirname, '../web/index.html'), 'utf8');
const code = html.slice(html.indexOf('function silentTrack(){'), html.indexOf('function simulate(ch){'));
let warnings = [], stops = 0, played = 0;
const ui = new Proxy({}, {get(o, k){ return o[k] ||= {srcObject:null, textContent:'', disabled:false, play(){played++; return Promise.resolve();}}; }});
class Peer {
  constructor(){ this.localDescription=null; this.remoteDescription=null; this.addedIce=[]; this.signalingState='stable'; }
  addTrack(){}
  async createOffer(){ return {type:'offer'}; }
  async createAnswer(){ return {type:'answer'}; }
  async setLocalDescription(v){this.localDescription=v;}
  async setRemoteDescription(v){this.remoteDescription=v;}
  async addIceCandidate(v){this.addedIce.push(v);}
  close(){this.closed=true;}
}
class WS {constructor(){this.readyState=1; this.sent=[];} send(s){this.sent.push(JSON.parse(s));} close(){this.readyState=3;}}
const sandbox = {
  pc:null, signalWs:null, peerId:null, myId:null, pendingIce:[], silentDest:null,
  localStream:{getAudioTracks:()=>[{}],getTracks:()=>[{stop(){stops++;}}]}, remoteStream:null,
  roomCode:'ABC123', URLSearchParams, location:{protocol:'https:',host:'192.168.1.2:8443',search:''},
  RTCPeerConnection:Peer, WebSocket:WS, MediaStream:class{},
  attachPipeline(){},detachPipeline(){},toast(m){warnings.push(m);}, $:k=>ui[k], ensureCtx(){},stopSim(){},
};
vm.createContext(sandbox); vm.runInContext(code, sandbox);
const receive = async data => sandbox.signalWs.onmessage({data:JSON.stringify(data)});
(async()=>{
  sandbox.connectSignal('ABC123');
  await receive({type:'joined', id:'new', peer_ids:['old','new']});
  assert.equal(sandbox.pc,null,'new joiner must wait, avoiding simultaneous offers');
  await receive({type:'ice',candidate:{candidate:'early'}});
  assert.equal(sandbox.pendingIce.length,1,'ICE is buffered before remote SDP');
  await receive({type:'offer',from:'old',sdp:{type:'offer'}});
  assert.equal(sandbox.pc.addedIce.length,1,'buffered ICE is applied after SDP');
  assert.equal(sandbox.signalWs.sent.at(-1).type,'answer');
  sandbox.pc.ontrack({streams:[{}]});
  assert.equal(played,1,'remote audio playback is requested');
  sandbox.endCall();
  assert.equal(stops,1,'microphone tracks stop on hangup');
  assert.equal(ui.remoteAudio.srcObject,null);
  sandbox.localStream = {getAudioTracks:()=>[{}]};
  sandbox.connectSignal('ABC123');
  await receive({type:'peer-joined',id:'other'});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(sandbox.signalWs.sent.at(-1).type,'offer','existing participant initiates offer');
  await receive({type:'peer-left'});
  assert.equal(sandbox.pc,null,'peer connection resets for rejoin');
  console.log('PASS signaling: offer collision, early ICE, answer, playback, hangup, rejoin');
})().catch(e=>{console.error(e);process.exitCode=1;});
