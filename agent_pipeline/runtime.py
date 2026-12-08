import json
from pydantic import BaseModel
from langchain_core.messages import HumanMessage, AIMessage
from iat_agent.interfaces.interfaces import ConfigCrate, InputCrate
from iat_agent.interfaces.lambdas import LambdaConfig
from iat_agent.interfaces.pipeline import ChainType
from iat_agent.lambdas.tools import IATTools
from iat_agent.pipelines.pipeline import IATAgentPipeline
from agent_pipeline.calculator import PremiumCalculator
from agent_pipeline.prompts import ANALYSIS, CHAT
import logging
import re


class NoArguments(BaseModel):
    pass


async def calculator_tool(evidence):
    config=LambdaConfig(name='calculate_premium',description='Calculate and reconcile premiums from selected policy evidence.',
                        lambda_class=PremiumCalculator,lambda_schema={'members_annotations':{}})
    config.lambda_schema=NoArguments
    config.config=evidence
    tools=await IATTools(ChainType.LANG_GRAPH_V2,logging.getLogger('insurance')).apply({'calculate_premium':config})
    return await tools['calculate_premium'].ainvoke({})


async def explain(payload,chat=False,history=None):
    # A bounded single-agent, single-response graph. Retrieval and calculator tool
    # are invoked by application policy, avoiding repeated searches on a small CPU model.
    allowed={s['id'] for s in payload.get('sources',[])} if not chat else {e['source'] for e in payload['evidence']}
    state={'name':'Messages','members_annotations':{'messages':'typing.Annotated[list[langchain_core.messages.AnyMessage], langgraph.graph.message.add_messages]'}}
    config=ConfigCrate(**{'chain_type':'LANG_GRAPH_V2',
      'llms':{'local':{'llm_type':'OPENAI','model_id':'qwen3:4b','service_endpoint':'http://localhost:11434/v1',
        'api_key':'ollama','project':'insurance','kwargs':{'temperature':0,'timeout':180,'max_retries':0,
        'response_format':{'type':'json_schema','json_schema':{'name':'policy_answer','strict':True,
           'schema':{'type':'object','properties':{'answer':{'type':'string'},'citations':{'type':'array','items':{'type':'string','enum':sorted(allowed)},'minItems':1}},'required':['answer','citations'],'additionalProperties':False}}},
        'extra_body':{'max_tokens':450,'reasoning_effort':'none','think':False}}}},
      'prompts':{'policy':{'prompt_type':'ROLE_PROMPT','prompt_order':['SYSTEM','PLACEHOLDER'],
        'prompt_snippets':{'SYSTEM':CHAT if chat else ANALYSIS,'PLACEHOLDER':'{messages}'}}},
      'agents':{'assistant':{'agent_type':'REACT','llm':'local','prompt':'policy','tools':[],'state':state}},
      'graphs':{'insurance':{'primary':{'start':['assistant']}}},
      'graph_states':{'insurance':{'primary':state}}})
    logger=logging.getLogger('insurance-agent')
    logger.setLevel(logging.WARNING)
    pipeline=await IATAgentPipeline.instantiate(config,logger=logger)
    try:
        messages=[]
        for question,answer in (history or [])[-2:]:messages.extend([HumanMessage(content=question),AIMessage(content=answer)])
        compact=dict(payload)
        if not chat:
            compact={k:v for k,v in payload.items() if k not in ('sources','rule_scope')}
            compact['source_references']=[{'id':s['id'],'section':s['section'],
                **({'rule_text':s['excerpt']} if s['id'].endswith('-S8') else {})} for s in payload['sources']]
        instruction=('Answer the question directly in at most 100 words.' if chat else
                     'The investigation is already calculated and complete. Explain its supplied outcome in 3 short sentences, at most 100 words. Do not enumerate document fields or repeat the analysis.')
        policy=CHAT if chat else ANALYSIS
        messages.append(HumanMessage(content=policy+'\nAll money is INR (Indian rupees), never dollars.\nDATA:\n'+json.dumps(compact,ensure_ascii=False)+'\n'+instruction+' Return JSON with answer and citations (source IDs from evidence). /no_think'))
        result=await pipeline.lowcode_pipeline_async(InputCrate(pipeline_placeholders={'messages':messages}),
                    predefined_runtime_graph_label='insurance',framework_config={'recursion_limit':4})
        final=result.output['messages'][-1]
        if not isinstance(final,AIMessage) or final.tool_calls or final.invalid_tool_calls or final.response_metadata.get('finish_reason')=='length':
            raise RuntimeError('The local model did not return a complete explanation.')
        response=json.loads(final.content)
        text=response['answer'].strip().replace('$','INR ')
        if not text or '<think>' in text: raise RuntimeError('No completed explanation returned.')
        cited=set(re.findall(r'\[(document_[12]-S\d+)\]',text))
        references=set(response['citations'])
        if cited-allowed or not references or references-allowed:
            raise RuntimeError('The model returned a source reference outside the supplied evidence.')
        return text+'\n\nSources: '+' '.join('['+key+']' for key in sorted(references))
    finally:
        await pipeline.acleanup()
