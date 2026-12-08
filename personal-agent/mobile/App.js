import React,{useEffect,useState,useRef} from 'react';
import {SafeAreaView,View,Text,TextInput,Pressable,ScrollView,StyleSheet} from 'react-native';
import * as SecureStore from 'expo-secure-store';
import * as Crypto from 'expo-crypto';
const C={ink:'#242820',paper:'#F6F5EF',green:'#65785C',line:'#D8DBD0'};
export default function App(){
 const [url,U]=useState(''),[token,T]=useState(''),[ready,R]=useState(false),[tab,S]=useState('대화'),[draft,D]=useState(''),[jobs,J]=useState([]),[memory,M]=useState([]),[status,H]=useState(null),[error,E]=useState(''),[busy,B]=useState(false);
 const pending=useRef(null);
 useEffect(()=>{(async()=>{U(await SecureStore.getItemAsync('agent_url')||'');T(await SecureStore.getItemAsync('agent_token')||'')})().catch(()=>E('저장 정보 읽기 실패'))},[]);
 async function request(path,method='GET',body){
   const base=url.trim().replace(/\/+$/,'');
   if(!/^https:\/\/[^/]+$/.test(base)||base.includes('@')) throw Error('개인 HTTPS 서버 주소가 필요해요.');
   const response=await fetch(base+path,{method,headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});
   if(!response.ok) throw Error('서버 응답 오류: '+response.status);
   return response.json();
 }
 async function refresh(){const [h,j,m]=await Promise.all([request('/health'),request('/jobs'),request('/memory')]);H(h);J(j);M(m)}
 useEffect(()=>{if(!ready)return;let active=true;const tick=()=>refresh().catch(e=>{if(active)E(e.message)});tick();const timer=setInterval(tick,3500);return()=>{active=false;clearInterval(timer)}},[ready,url,token]);
 async function connect(){try{E('');await refresh();await SecureStore.setItemAsync('agent_url',url);await SecureStore.setItemAsync('agent_token',token);R(true)}catch(e){E(e.message)}}
 async function submit(){if(!draft.trim()||busy)return;B(true);try{E('');if(tab==='기억'){await request('/memory','POST',{content:draft.trim()})}else{if(!pending.current||pending.current.prompt!==draft.trim())pending.current={id:Crypto.randomUUID(),prompt:draft.trim()};await request('/jobs','POST',pending.current);pending.current=null}D('');await refresh()}catch(e){E(e.message)}finally{B(false)}}
 async function remove(item){try{await request('/memory/'+item.id,'DELETE');await refresh()}catch(e){E(e.message)}}
 const button=(label,fn,disabled=false)=><Pressable disabled={disabled} onPress={fn} style={[styles.button,disabled&&{opacity:.45}]}><Text style={styles.white}>{label}</Text></Pressable>;
 return <SafeAreaView style={styles.root}>
 <View style={styles.header}><Text style={styles.brand}>PERSONAL AGENT</Text><Text style={styles.small}>{ready?'개인 서버 연결됨':'연결 필요'}</Text></View>
 {!ready?<ScrollView contentContainerStyle={styles.page}><View style={styles.avatar}><Text style={{fontSize:56,color:C.green}}>◕‿◕</Text></View><Text style={styles.title}>나의 AI, 나의 공간</Text><Text style={styles.small}>개인 HTTPS 서버와 연결하면 실제 로컬 모델에 요청할 수 있어요.</Text><TextInput autoCapitalize="none" value={url} onChangeText={U} placeholder="https://개인서버" style={styles.input}/><TextInput secureTextEntry autoCapitalize="none" value={token} onChangeText={T} placeholder="개인 접근 토큰" style={styles.input}/>{button('연결 확인',connect)}</ScrollView>:<>
 <View style={styles.hero}><View style={styles.avatar}><Text style={{fontSize:46,color:C.green}}>◕‿◕</Text></View><Text style={styles.title}>{tab==='기억'?'내가 기억하는 것':'무엇을 도와줄까?'}</Text><Text style={styles.small}>{status?.local_model_configured?'로컬 모델 설정됨':'로컬 모델 미설정'} · 유료 호출 및 외부 행동 비활성</Text></View>
 <ScrollView style={{flex:1}} contentContainerStyle={styles.page}>
 {tab==='기억'?memory.map(m=><View style={styles.card} key={m.id}><Text style={styles.text}>{m.content}</Text><Pressable onPress={()=>remove(m)}><Text style={styles.small}>삭제</Text></Pressable></View>):jobs.map(j=><View style={styles.card} key={j.id}><Text style={styles.text}>{j.prompt}</Text><Text style={styles.small}>{({queued:'대기',running:'실행 중',done:'완료',failed:'실패'})[j.state]||j.state}</Text>{!!j.answer&&<Text style={styles.text}>{j.answer}</Text>}{!!j.error&&<Text style={styles.small}>{j.error}</Text>}</View>)}
 </ScrollView>
 {tab!=='작업'&&<View style={styles.composer}><TextInput multiline value={draft} onChangeText={D} placeholder={tab==='기억'?'직접 저장할 기억':'무엇이든 이야기해 줘'} style={[styles.input,{flex:1}]}/>{button(busy?'전송 중':'보내기',submit,busy)}</View>}
 <View style={styles.nav}>{['대화','작업','기억'].map(t=><Pressable key={t} onPress={()=>{S(t);D('')}}><Text style={{color:tab===t?C.green:C.ink,fontWeight:tab===t?'700':'400'}}>{t}</Text></Pressable>)}<Pressable onPress={async()=>{R(false);T('');J([]);M([]);H(null);pending.current=null;await SecureStore.deleteItemAsync('agent_token')}}><Text style={styles.small}>연결 해제</Text></Pressable></View>
 </>}
 {!!error&&<Text accessibilityRole="alert" style={styles.error}>{error}</Text>}
 </SafeAreaView>
}
const styles=StyleSheet.create({root:{flex:1,backgroundColor:C.paper,paddingTop:12},header:{padding:20,flexDirection:'row',justifyContent:'space-between',alignItems:'center'},brand:{fontSize:12,letterSpacing:2,fontWeight:'700',color:C.ink},page:{padding:20,gap:12},hero:{alignItems:'center',padding:12,gap:8},avatar:{width:96,height:96,borderRadius:48,backgroundColor:'#E4E9D9',alignItems:'center',justifyContent:'center',alignSelf:'center'},title:{fontSize:24,fontWeight:'600',color:C.ink},small:{fontSize:12,color:'#555D51'},text:{fontSize:15,lineHeight:22,color:C.ink},card:{backgroundColor:'white',borderRadius:18,padding:16,gap:8,borderWidth:1,borderColor:C.line},input:{padding:13,borderWidth:1,borderColor:C.line,borderRadius:16,backgroundColor:'white',color:C.ink},button:{backgroundColor:C.green,padding:14,borderRadius:16,alignItems:'center',justifyContent:'center'},white:{color:'white',fontWeight:'600'},composer:{flexDirection:'row',padding:12,gap:8,alignItems:'center'},nav:{padding:18,flexDirection:'row',justifyContent:'space-around'},error:{color:'#A13737',padding:12}});
