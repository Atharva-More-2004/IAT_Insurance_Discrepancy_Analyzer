import asyncio
import logging
from uuid import uuid4
from fastapi import HTTPException
from pydantic import BaseModel,Field
from iat_service.router import IATRouter
from iat_service.models import IATAppRouters,IATRouterArgs
from retrieval_pipeline.policies import retrieve
from agent_pipeline.runtime import explain,calculator_tool

verified_uploads=set()
sessions={}
by_upload={}
model_lock=asyncio.Lock()
tasks=set()


class AnalysisRequest(BaseModel):
    upload_id:str=Field(min_length=1,max_length=100)


class ChatRequest(BaseModel):
    analysis_id:str=Field(min_length=1,max_length=100)
    message:str=Field(min_length=1,max_length=1500)


async def analyse(session):
    try:
        async with model_lock:
            session['stage']='Collecting evidence from both policies'
            evidence=await retrieve(session['upload_id'])
            session['stage']='Checking premium calculations'
            report=await calculator_tool(evidence)
            session['stage']='Waiting for LLM — preparing your explanation'
            report['explanation']=await asyncio.wait_for(explain(report),timeout=210)
            session.update(status='COMPLETE',stage='Analysis complete',report=report)
    except Exception as error:
        logging.getLogger('insurance').exception('Analysis failed')
        session.update(status='ERROR',stage='Analysis failed',error=str(error) if isinstance(error,ValueError) else 'Analysis could not complete. Check database/model availability and server logs, then retry.')


def public(session):
    return {k:v for k,v in session.items() if k not in ('history','chat_lock')}


class AnalysisRouter(IATRouter):
    async def __call__(self,request:AnalysisRequest)->dict:
        if request.upload_id not in verified_uploads:
            raise HTTPException(404,'This upload is not verified in this server session. Upload the pair again after a server restart.')
        existing=by_upload.get(request.upload_id)
        if existing and sessions[existing]['status']!='ERROR':return public(sessions[existing])
        key='analysis-'+uuid4().hex
        session={'analysis_id':key,'upload_id':request.upload_id,'status':'RUNNING','stage':'Waiting for local model availability',
                 'report':None,'error':None,'history':[],'chat_lock':asyncio.Lock()}
        sessions[key]=session;by_upload[request.upload_id]=key
        task=asyncio.create_task(analyse(session));tasks.add(task);task.add_done_callback(tasks.discard)
        return public(session)


class StatusRouter(IATRouter):
    async def __call__(self,analysis_id:str)->dict:
        if analysis_id not in sessions:raise HTTPException(404,'Analysis session not found. Start a new analysis.')
        return public(sessions[analysis_id])


class ChatRouter(IATRouter):
    async def __call__(self,request:ChatRequest)->dict:
        session=sessions.get(request.analysis_id)
        if not session or session['status']!='COMPLETE':raise HTTPException(409,'Complete the policy analysis first.')
        question=request.message.strip()
        if not question:raise HTTPException(422,'Enter a question.')
        if session['chat_lock'].locked():raise HTTPException(409,'A reply is already being prepared.')
        async with session['chat_lock'],model_lock:
            try:
                recent=session['history'][-2:]
                search='\n'.join(q for q,a in recent)+'\n'+question
                evidence=await retrieve(session['upload_id'],search)
                report={k:v for k,v in session['report'].items() if k not in ('sources','explanation')}
                passages=[{'source':f"{e['metadata']['document_role']}-S{e['metadata']['section_number']}",
                           'filename':e['metadata']['filename'],'pages':e['metadata']['page_numbers'],'text':e['text']} for e in evidence]
                answer=await asyncio.wait_for(explain({'question':question,'report':report,'evidence':passages},True,recent),210)
                session['history'].append((question,answer));session['history']=session['history'][-2:]
                return {'answer':answer,'sources':passages,'analysis_id':request.analysis_id}
            except Exception as error:
                logging.getLogger('insurance').exception('Chat failed')
                raise HTTPException(503,'The reply could not complete. Please retry after checking local services.') from error


def router_configs():
    return {name:IATAppRouters(label=name,router_class=cls,
            router_args=IATRouterArgs(path=path,methods=[method],response_model=dict))
            for name,cls,path,method in [('analysis',AnalysisRouter,'/api/analysis','POST'),
            ('analysis_status',StatusRouter,'/api/analysis/{analysis_id}','GET'),('chat',ChatRouter,'/api/chat','POST')]}
