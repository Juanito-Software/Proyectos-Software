import json
from langchain_core.messages import AIMessage, ToolMessage, HumanMessage
from core.browser_contract import select_profile, verify_browser

TASK = "Abre Google Chrome, entra en YouTube, busca jujalag, reproduce el primer vídeo de los resultados."
HOME = "https://www.youtube.com/"
RESULTS = HOME + "results?search_query=jujalag"
VIDEO = HOME + "watch?v=first"
OTHER = HOME + "watch?v=other"

def evidence(name, **kwargs):
    return ToolMessage(name=name, content=json.dumps({"ok":True, **kwargs}), tool_call_id=name)

def steps():
    return [
        evidence("browser_open",url=HOME),
        evidence("browser_type",value="jujalag",ref="s1e1"),
        evidence("browser_press_key",key="Enter",ref="s1e1"),
        evidence("browser_snapshot",url=RESULTS,first_video={"href":VIDEO,"ref":"s2e2"}),
        evidence("browser_click",target={"href":VIDEO,"media_result":True}),
        evidence("browser_media_status",url=VIDEO,title="Vídeo",playing=True,start_time=.5,end_time=1.8),
    ]

def test_browser_profile_and_mixed():
    assert select_profile(TASK) == "browser"
    assert select_profile("Busca en Google y guarda un archivo") == "general"
    assert select_profile("crea un archivo") == "coder"

def test_complete_evidence():
    assert verify_browser(TASK,steps())[0] == "verified"

def test_blank_model_response_cannot_verify():
    assert verify_browser(TASK,[AIMessage(content="")])[0] == "failed"

def test_direct_url_does_not_count_as_search():
    s=steps(); s[1:3]=[evidence("browser_navigate",url=RESULTS)]
    assert verify_browser(TASK,s)[0] == "failed"

def test_wrong_video_does_not_verify():
    s=steps(); s[4]=evidence("browser_click",target={"href":OTHER,"media_result":True})
    assert verify_browser(TASK,s)[0] == "failed"

def test_paused_or_nonadvancing_video_does_not_verify():
    s=steps(); s[5]=evidence("browser_media_status",url=VIDEO,playing=True,start_time=1,end_time=1)
    assert verify_browser(TASK,s)[0] == "failed"

def test_ad_does_not_verify():
    s=steps(); s[5]=evidence("browser_media_status",url=VIDEO,playing=True,start_time=1,end_time=2,ad_detected=True)
    assert verify_browser(TASK,s)[0] == "failed"

def test_unrecognized_task_is_unverified():
    assert verify_browser("Consulta las noticias",steps())[0] == "unverified"


def test_explicit_search_field_wording_from_real_run():
    task = "Abre Google Chrome, entra en YouTube, escribe jujalag en el buscador, reproduce el primer vídeo y comprueba que se está reproduciendo."
    assert select_profile(task) == "browser"
    assert verify_browser(task, steps())[0] == "verified"
    assert verify_browser(task, steps()[:4])[0] == "failed"
